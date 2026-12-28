const SCHEME_RE = /^https?:\/\//i;
const APP_SHELL_PATH_RE = /\/(?:ui|mobile(?:\/.*)?|connect)$/i;
const HOST_RE =
  /^(localhost|\[[0-9a-f:]+\]|(\d{1,3}\.){3}\d{1,3}|[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*)(:\d{1,5})?$/i;

function isPrivateHost(hostPort: string): boolean {
  const host = hostPort.toLowerCase().replace(/:\d+$/, '');
  if (host === 'localhost' || host.endsWith('.local') || host.endsWith('.ts.net')) return true;
  if (host.startsWith('127.') || host.startsWith('10.') || host.startsWith('192.168.')) return true;
  if (host.startsWith('172.')) {
    const second = Number(host.split('.')[1]);
    return second >= 16 && second <= 31;
  }
  if (host.startsWith('100.')) {
    // Tailscale hands out 100.64.0.0/10 addresses.
    const second = Number(host.split('.')[1]);
    return second >= 64 && second <= 127;
  }
  if (host === '[::1]' || host.startsWith('[')) return true;
  return false;
}

/**
 * Turns what a person types ("100.64.1.2:8000", "agent.example.com/") into a
 * clean base URL. Private/Tailscale addresses default to http, public names to https.
 */
export function normalizeBaseUrl(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) throw new Error('Enter your server address.');
  let value = trimmed.replace(/[?#].*$/, '').replace(/\/+$/, '');
  if (!value) throw new Error('Enter your server address.');

  let scheme: string;
  let rest: string;
  if (SCHEME_RE.test(value)) {
    const match = value.match(/^(https?):\/\/(.*)$/i)!;
    scheme = match[1].toLowerCase();
    rest = match[2];
  } else {
    rest = value;
    scheme = '';
  }

  const slash = rest.indexOf('/');
  const hostPort = slash === -1 ? rest : rest.slice(0, slash);
  let path = slash === -1 ? '' : rest.slice(slash).replace(/\/+$/, '');
  path = path.replace(APP_SHELL_PATH_RE, '');
  if (!HOST_RE.test(hostPort)) {
    throw new Error('That does not look like a server address, for example http://100.64.1.2:8000');
  }
  if (!scheme) scheme = isPrivateHost(hostPort) ? 'http' : 'https';
  return `${scheme}://${hostPort}${path}`;
}

/** True when the address is reachable only on a local network or a private VPN. */
export function isPrivateServer(baseUrl: string): boolean {
  const match = baseUrl.match(/^https?:\/\/([^/]+)/i);
  return match ? isPrivateHost(match[1]) : false;
}
