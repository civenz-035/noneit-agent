/**
 * Typed contract for `window.parDesktop`, the only bridge the desktop shell exposes
 * to the renderer. Keep this file in step with desktop/src/preload.js.
 */

export type BackendState = "stopped" | "starting" | "ready" | "error";
export type BackendPhase = "python" | "port" | "boot" | "ready" | null;

export interface BackendStatus {
  state: BackendState;
  phase: BackendPhase;
  port: number | null;
  url: string | null;
  error: { code: string; message: string; detail: string } | null;
  pid: number | null;
  logFile: string;
  projectRoot: string;
}

export interface DesktopInfo {
  version: string;
  platform: "darwin" | "win32" | "linux" | string;
  arch: string;
  versions: { electron: string; chrome: string; node: string };
  backend: BackendStatus;
  userData: string;
}

export interface DialogOptions {
  title?: string;
  defaultPath?: string;
  buttonLabel?: string;
  filters?: { name: string; extensions: string[] }[];
}

export type DesktopCommand =
  | "palette"
  | "new-chat"
  | "focus-prompt"
  | "open-workspace"
  | "open-settings"
  | "toggle-theme";

export interface ParDesktop {
  readonly isDesktop: true;
  readonly platform: string;
  info(): Promise<DesktopInfo>;
  readonly backend: {
    status(): Promise<BackendStatus>;
    restart(): Promise<BackendStatus>;
    pickProject(): Promise<BackendStatus | null>;
    onStatus(callback: (status: BackendStatus) => void): () => void;
  };
  readonly dialogs: {
    openFolder(options?: DialogOptions): Promise<string | null>;
    openFile(options?: DialogOptions): Promise<string | null>;
    saveFile(options?: DialogOptions): Promise<string | null>;
  };
  readonly window: {
    openSession(sessionId: string): Promise<boolean>;
    toggleFullScreen(): void;
    minimize(): void;
    toggleMaximize(): void;
    close(): void;
  };
  readonly shell: {
    openExternal(url: string): Promise<boolean>;
    showItemInFolder(path: string): Promise<boolean>;
  };
  readonly app: {
    setBadge(count: number): void;
    about(): Promise<boolean>;
    openLogsFolder(): Promise<boolean>;
    openDataFolder(): Promise<boolean>;
    quit(): void;
  };
  onCommand(callback: (command: DesktopCommand) => void): () => void;
}

declare global {
  interface Window {
    parDesktop?: ParDesktop;
  }
}
