/**
 * Typed contract for `window.parDesktop`, the only bridge the desktop shell exposes
 * to the renderer. Keep this file in step with desktop/src/preload.js.
 */

export type BackendState = "stopped" | "starting" | "ready" | "error";
export type BackendPhase = "python" | "port" | "boot" | "remote" | "ready" | null;
export type ConnectionMode = "local" | "remote";

export interface BackendStatus {
  state: BackendState;
  phase: BackendPhase;
  port: number | null;
  url: string | null;
  error: { code: string; message: string; detail: string } | null;
  pid: number | null;
  logFile: string;
  projectRoot: string;
  mode?: ConnectionMode;
  insecure?: boolean;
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
  | "toggle-theme"
  | "connection-settings"
  | "restart-backend";

export interface ConnectionConfig {
  mode: ConnectionMode;
  remoteUrl: string;
  hasToken: boolean;
  insecure: boolean;
  encryptionAvailable: boolean;
}

export interface ConnectionSaveInput {
  mode?: ConnectionMode;
  remoteUrl?: string;
  token?: string;
  clearToken?: boolean;
}

export interface ConnectionSaveResult {
  ok: boolean;
  error: string;
  config: ConnectionConfig;
  status?: BackendStatus;
}

export interface ConnectionTestInput {
  remoteUrl?: string;
  token?: string;
}

export interface ConnectionTestResult {
  ok: boolean;
  code: string;
  status: number;
  error: { code: string; message: string; detail: string } | null;
}

export interface ConnectionError {
  code: string;
  message: string;
  detail: string;
}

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
  readonly connection: {
    getConfig(): Promise<ConnectionConfig>;
    saveConfig(config: ConnectionSaveInput): Promise<ConnectionSaveResult>;
    test(config: ConnectionTestInput): Promise<ConnectionTestResult>;
    retry(): Promise<BackendStatus>;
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
