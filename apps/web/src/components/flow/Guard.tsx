"use client";
import {Component, type ReactNode} from "react";
import styles from "./flow.module.css";

/** A fault in one part of the screen stays there: the other parts can still be used, and nothing that was saved is touched.
 * ``mark`` changes when there is something new to show; then it is tried again. */
export class Guard extends Component<{name: string; mark: unknown; children: ReactNode}, {failed: boolean}> {
  state = {failed: false};
  static getDerivedStateFromError() {return {failed: true};}
  componentDidUpdate(before: {mark: unknown}) {if (this.state.failed && before.mark !== this.props.mark) this.setState({failed: false});}
  render() {
    if (!this.state.failed) return this.props.children;
    return <section className={styles.panel} aria-label={this.props.name}><p role="alert">{this.props.name}を表示できない。画像と結果は、保存されている。</p>
      <button type="button" className={styles.button} onClick={() => this.setState({failed: false})}>もう一度表示する</button></section>;
  }
}
