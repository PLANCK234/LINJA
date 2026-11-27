//! Minimal HTTP/1.1 client for the LINJA backend on 127.0.0.1 only.
//!
//! The shell talks to exactly one local server, so the standard library is enough and
//! no HTTP crate is added (AGENTS.md: no new dependencies without need). Handles
//! Content-Length and chunked bodies, and streams Server-Sent Events line by line.

use std::{
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpStream},
    time::Duration,
};

#[derive(Clone, Debug)]
pub struct Endpoint {
    pub addr: SocketAddr,
    pub token: String,
}

impl Endpoint {
    /// `url` is what `linja serve` writes to run/api.json, e.g. http://127.0.0.1:8765.
    pub fn from_url(url: &str, token: &str) -> Result<Self, String> {
        let rest = url
            .strip_prefix("http://")
            .ok_or_else(|| format!("unsupported backend url {url}"))?;
        let host_port = rest.trim_end_matches('/');
        let addr: SocketAddr = host_port
            .replace("localhost", "127.0.0.1")
            .parse()
            .map_err(|e| format!("bad backend address {host_port}: {e}"))?;
        if !addr.ip().is_loopback() {
            return Err("the shell only talks to a backend on this computer".into());
        }
        Ok(Self {
            addr,
            token: token.to_string(),
        })
    }

    pub fn base_url(&self) -> String {
        format!("http://{}", self.addr)
    }
}

fn connect(ep: &Endpoint, read_timeout: Option<Duration>) -> Result<TcpStream, String> {
    let stream =
        TcpStream::connect_timeout(&ep.addr, Duration::from_secs(3)).map_err(|e| e.to_string())?;
    stream
        .set_read_timeout(read_timeout)
        .map_err(|e| e.to_string())?;
    Ok(stream)
}

fn write_request(
    stream: &mut TcpStream,
    ep: &Endpoint,
    method: &str,
    path: &str,
    body: Option<&str>,
) -> Result<(), String> {
    let body = body.unwrap_or("");
    let head = format!(
        "{method} {path} HTTP/1.1\r\nHost: {}\r\nAuthorization: Bearer {}\r\nAccept: */*\r\n\
         Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        ep.addr,
        ep.token,
        body.len()
    );
    stream
        .write_all(head.as_bytes())
        .map_err(|e| e.to_string())?;
    stream.write_all(body.as_bytes()).map_err(|e| e.to_string())
}

/// Reads the status line and headers. Returns (status, chunked).
fn read_head(reader: &mut impl BufRead) -> Result<(u16, bool), String> {
    let mut line = String::new();
    reader.read_line(&mut line).map_err(|e| e.to_string())?;
    let status: u16 = line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| format!("bad status line: {}", line.trim()))?;
    let mut chunked = false;
    loop {
        line.clear();
        reader.read_line(&mut line).map_err(|e| e.to_string())?;
        let header = line.trim_end();
        if header.is_empty() {
            break;
        }
        let lower = header.to_ascii_lowercase();
        if lower.starts_with("transfer-encoding:") && lower.contains("chunked") {
            chunked = true;
        }
    }
    Ok((status, chunked))
}

/// Decodes a chunked body as a plain byte stream.
struct Chunked<R: BufRead> {
    inner: R,
    left: usize,
    done: bool,
}

impl<R: BufRead> Read for Chunked<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        if self.done {
            return Ok(0);
        }
        if self.left == 0 {
            let mut size = String::new();
            self.inner.read_line(&mut size)?;
            let size = size.trim();
            if size.is_empty() {
                // CRLF after the previous chunk's data
                let mut next = String::new();
                self.inner.read_line(&mut next)?;
                return self.read_size_then(buf, next.trim());
            }
            return self.read_size_then(buf, size);
        }
        let take = buf.len().min(self.left);
        let n = self.inner.read(&mut buf[..take])?;
        self.left -= n;
        Ok(n)
    }
}

impl<R: BufRead> Chunked<R> {
    fn read_size_then(&mut self, buf: &mut [u8], size: &str) -> std::io::Result<usize> {
        let hex = size.split(';').next().unwrap_or("0");
        self.left = usize::from_str_radix(hex, 16)
            .map_err(|_| std::io::Error::new(std::io::ErrorKind::InvalidData, "bad chunk size"))?;
        if self.left == 0 {
            self.done = true;
            return Ok(0);
        }
        self.read(buf)
    }
}

/// One request, whole response. Returns (status, body).
pub fn request(
    ep: &Endpoint,
    method: &str,
    path: &str,
    body: Option<&str>,
    timeout: Duration,
) -> Result<(u16, String), String> {
    let mut stream = connect(ep, Some(timeout))?;
    write_request(&mut stream, ep, method, path, body)?;
    let mut reader = BufReader::new(stream);
    let (status, chunked) = read_head(&mut reader)?;
    let mut text = String::new();
    if chunked {
        Chunked {
            inner: reader,
            left: 0,
            done: false,
        }
        .read_to_string(&mut text)
        .map_err(|e| e.to_string())?;
    } else {
        reader
            .read_to_string(&mut text)
            .map_err(|e| e.to_string())?;
    }
    Ok((status, text))
}

pub fn get(ep: &Endpoint, path: &str) -> Result<(u16, String), String> {
    request(ep, "GET", path, None, Duration::from_secs(10))
}

pub fn post(
    ep: &Endpoint,
    path: &str,
    body: &str,
    timeout: Duration,
) -> Result<(u16, String), String> {
    request(ep, "POST", path, Some(body), timeout)
}

/// Streams /api/events and calls `on_event(type, data)` for each event until the
/// connection ends or `keep_going` returns false.
pub fn stream_events(
    ep: &Endpoint,
    path: &str,
    mut on_event: impl FnMut(&str, &str),
    keep_going: impl Fn() -> bool,
) -> Result<(), String> {
    // A long read timeout: the server sends a keep-alive comment every second.
    let mut stream = connect(ep, Some(Duration::from_secs(30)))?;
    write_request(&mut stream, ep, "GET", path, None)?;
    let mut reader = BufReader::new(stream);
    let (status, chunked) = read_head(&mut reader)?;
    if status != 200 {
        return Err(format!("event stream answered HTTP {status}"));
    }
    let body: Box<dyn BufRead> = if chunked {
        Box::new(BufReader::new(Chunked {
            inner: reader,
            left: 0,
            done: false,
        }))
    } else {
        Box::new(reader)
    };
    let (mut event, mut data) = (String::new(), String::new());
    for line in body.lines() {
        if !keep_going() {
            return Ok(());
        }
        let line = line.map_err(|e| e.to_string())?;
        if line.is_empty() {
            if !data.is_empty() {
                on_event(if event.is_empty() { "message" } else { &event }, &data);
            }
            event.clear();
            data.clear();
        } else if let Some(v) = line.strip_prefix("event:") {
            event = v.trim().to_string();
        } else if let Some(v) = line.strip_prefix("data:") {
            data.push_str(v.trim_start());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn endpoint_only_accepts_loopback() {
        assert!(Endpoint::from_url("http://127.0.0.1:8765", "t").is_ok());
        assert!(Endpoint::from_url("http://localhost:8765", "t").is_ok());
        assert!(Endpoint::from_url("http://192.168.1.2:8765", "t").is_err());
        assert!(Endpoint::from_url("https://127.0.0.1:8765", "t").is_err());
    }

    #[test]
    fn chunked_bodies_decode() {
        let raw = b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n";
        let mut out = String::new();
        Chunked {
            inner: &raw[..],
            left: 0,
            done: false,
        }
        .read_to_string(&mut out)
        .unwrap();
        assert_eq!(out, "hello world");
    }
}
