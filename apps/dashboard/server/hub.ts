import { EventEmitter } from 'node:events';
import type { Response } from 'express';

/** Events that should make open dashboard pages refresh their data. Log lines and progress ticks are excluded. */
const REFRESH_EVENTS = new Set(['queued', 'finished', 'done', 'status', 'finding', 'defect', 'manual-result']);

/** Tiny pub/sub used for Server-Sent Events (live run logs, explorer progress, page refresh hints). */
class Hub extends EventEmitter {
  publish(channel: string, event: string, data: unknown) {
    this.emit(channel, { event, data });
    if (channel !== 'activity' && REFRESH_EVENTS.has(event)) this.emit('activity', { event: `${channel}:${event}`, data: null });
  }

  /**
   * Streams a channel to an HTTP response as text/event-stream until the client disconnects.
   * The "activity" channel is sent as unnamed messages so one onmessage handler receives everything.
   */
  stream(res: Response, channel: string) {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive', 'X-Accel-Buffering': 'no' });
    res.write(': connected\n\n');
    const named = channel !== 'activity';
    const send = (m: { event: string; data: unknown }) =>
      res.write(named ? `event: ${m.event}\ndata: ${JSON.stringify(m.data)}\n\n` : `data: ${JSON.stringify({ event: m.event })}\n\n`);
    const ping = setInterval(() => res.write(': ping\n\n'), 20_000);
    this.on(channel, send);
    res.on('close', () => {
      clearInterval(ping);
      this.off(channel, send);
    });
  }
}

export const hub = new Hub();
hub.setMaxListeners(200);
