import { Component, type ErrorInfo, type ReactNode } from "react";
import { t } from "../i18n";

/* One broken part must never leave the student on a dead page (owner, 2026-11-26: "不要让我卡死在
 * 某个界面"). The page that failed says so, keeps the navigation working, and offers to try again
 * or go home. A new route clears it. */
type Props = { children: ReactNode; reset: string };
type State = { error: Error | null; reset: string };

export class PageGuard extends Component<Props, State> {
  state: State = { error: null, reset: this.props.reset };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.reset !== state.reset ? { error: null, reset: props.reset } : null;
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("page failed", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <section className="card stack page-guard" role="alert">
        <h2>{t("guard.title")}</h2>
        <p className="muted">{t("guard.body")}</p>
        <pre className="small page-guard-detail">{String(this.state.error.message || this.state.error)}</pre>
        <div className="card-row">
          <button className="button button-primary" type="button" onClick={() => this.setState({ error: null })}>
            {t("guard.retry")}
          </button>
          <a className="button" href="#/">
            {t("guard.home")}
          </a>
          <button className="button" type="button" onClick={() => window.location.reload()}>
            {t("guard.reload")}
          </button>
        </div>
      </section>
    );
  }
}
