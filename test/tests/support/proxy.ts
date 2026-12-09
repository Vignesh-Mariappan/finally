/**
 * A tiny HTTP forward proxy run inside the test process, used to simulate a real network
 * drop: `drop()` destroys every open socket (including a live SSE stream) and `block()`
 * refuses new connections until `unblock()`. Chromium's offline emulation does not
 * terminate an already-open EventSource, so this is the reliable way to cut the stream.
 */
import http from 'node:http';
import net from 'node:net';

export interface ChaosProxy {
  url: string;
  drop(): void;
  block(): void;
  unblock(): void;
  close(): Promise<void>;
}

export async function startChaosProxy(target: string): Promise<ChaosProxy> {
  const upstream = new URL(target);
  const sockets = new Set<net.Socket>();
  const upstreamReqs = new Set<http.ClientRequest>();
  let blocked = false;

  const server = http.createServer((req, res) => {
    const out = http.request(
      {
        hostname: upstream.hostname,
        port: upstream.port || 80,
        method: req.method,
        path: req.url,
        headers: { ...req.headers, host: upstream.host },
      },
      (up) => {
        res.writeHead(up.statusCode ?? 502, up.headers);
        res.flushHeaders();
        up.pipe(res);
      },
    );
    upstreamReqs.add(out);
    out.on('close', () => upstreamReqs.delete(out));
    out.on('error', () => res.destroy());
    req.pipe(out);
  });
  server.on('connection', (s) => {
    if (blocked) {
      s.destroy();
      return;
    }
    sockets.add(s);
    s.on('close', () => sockets.delete(s));
  });

  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address() as net.AddressInfo;

  const drop = () => {
    for (const s of sockets) s.destroy();
    for (const r of upstreamReqs) r.destroy();
  };
  return {
    url: `http://127.0.0.1:${port}`,
    drop,
    block: () => {
      blocked = true;
      drop();
    },
    unblock: () => {
      blocked = false;
    },
    close: () =>
      new Promise<void>((resolve) => {
        drop();
        server.close(() => resolve());
      }),
  };
}
