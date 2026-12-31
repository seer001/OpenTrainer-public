import { Component, type ReactNode } from "react";

import { Button } from "../ui";

type Props = {
  children: ReactNode;
  onReload: () => void;
};

type State = {
  failed: boolean;
};

/** Keep a rejected lazy map chunk inside the optional map enhancement.
 *
 * The local SVG route is rendered outside this boundary, so a network, cache,
 * or render failure in the map bundle cannot replace Activity Detail's page-
 * level content. Reload is deliberate: a rejected dynamic-import promise may
 * remain cached by the browser and is not safe to "retry" in place.
 */
export class ActivityMapBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <div className="route-map-failure" role="alert">
          <strong>地圖模組載入失敗</strong>
          <p>本機 SVG 路線仍可使用；重新載入前不會再嘗試下載地圖程式。</p>
          <Button variant="secondary" onClick={this.props.onReload}>
            重新載入此頁
          </Button>
        </div>
      );
    }
    return this.props.children;
  }
}
