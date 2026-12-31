import { Component, type ErrorInfo, type ReactNode } from "react";

type Props = { children: ReactNode };
type State = { error: Error | null };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("React render error", error, info);
  }

  render(): ReactNode {
    if (this.state.error) {
      return (
        <div className="page-state page-state-error" role="alert">
          <p className="eyebrow">應用程式錯誤</p>
          <h1>頁面暫時無法顯示</h1>
          <p>請重新整理頁面；本機資料不會因此被刪除。</p>
          <button type="button" onClick={() => window.location.reload()}>
            重新整理
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
