/* Line icons for the sidebar (DESIGN §5): one stroke weight, drawn on a 20-unit grid,
 * coloured by the link's text colour. Original drawings. */

const PATHS: Record<string, string> = {
  // Today: a calendar page with a dot for "now".
  "nav.today": "M4.5 4h11a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15.5v-10A1.5 1.5 0 0 1 4.5 4z M3 8h14 M7 2.5v3 M13 2.5v3",
  // Assignments: a sheet with a folded corner and a tick.
  "nav.assignments": "M6 2.5h6l4 4v10a1.5 1.5 0 0 1-1.5 1.5h-8.5A1.5 1.5 0 0 1 4.5 16.5v-12.5A1.5 1.5 0 0 1 6 2.5z M12 2.5v4h4 M7.5 12l2 2 3.5-4",
  // Courses: an open book.
  "nav.courses": "M10 5.5C8.5 4.2 6 3.8 3 4v11c3-.2 5.5.2 7 1.5 1.5-1.3 4-1.7 7-1.5V4c-3-.2-5.5.2-7 1.5z M10 5.5v11",
  // Companion: a small round face with two ears.
  "nav.companion": "M10 17a6 6 0 1 0 0-12 6 6 0 0 0 0 12z M5.2 7.2 4 3.5l3.6 1.6 M14.8 7.2 16 3.5l-3.6 1.6 M8 11.5h.01 M12 11.5h.01 M8.6 13.8c.8.6 2 .6 2.8 0",
  // Reading: browser-like tabs.
  "nav.viewer": "M3 7.5h14v8a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15.5z M3 7.5V5a1.5 1.5 0 0 1 1.5-1.5h3.5l1.5 4 M10 3.5h4.5l1 4",
  // Files: a folder.
  "nav.files": "M2.5 6a1.5 1.5 0 0 1 1.5-1.5h3.5l1.5 2h7A1.5 1.5 0 0 1 17.5 8v6.5a1.5 1.5 0 0 1-1.5 1.5H4a1.5 1.5 0 0 1-1.5-1.5z",
  // Usage: a gauge.
  "nav.usage": "M3 14.5a7 7 0 1 1 14 0 M10 14.5l3.2-4.6 M3 14.5h1.5 M15.5 14.5H17",
  // Settings: three sliders.
  "nav.settings": "M3 6h3 M9.5 6H17 M3 10h8.5 M15 10h2 M3 14h4.5 M11 14h6",
};
const KNOBS: Record<string, [number, number][]> = { "nav.settings": [[7.7, 6], [13.2, 10], [9.2, 14]] };

export function NavIcon({ name }: { name: string }) {
  const d = PATHS[name];
  if (!d) return null;
  return (
    <svg className="nav-icon" viewBox="0 0 20 20" aria-hidden="true">
      <path d={d} />
      {(KNOBS[name] ?? []).map(([cx, cy]) => (
        <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="1.8" />
      ))}
      {name === "nav.today" && <circle className="nav-icon-dot" cx="10" cy="12.2" r="1.6" />}
    </svg>
  );
}
