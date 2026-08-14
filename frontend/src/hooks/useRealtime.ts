import { useCallback, useEffect, useRef, useState } from "react";

import type { PresenceActiveCell, RealtimeEvent } from "../types";

const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL || "ws://localhost:8000";

function closeSocketAfterOpen(socket: WebSocket | null): void {
  if (!socket) return;
  if (socket.readyState === WebSocket.CONNECTING) {
    socket.onmessage = null;
    socket.onerror = null;
    socket.onclose = null;
    socket.onopen = () => socket.close();
    return;
  }
  if (socket.readyState === WebSocket.OPEN) {
    socket.close();
  }
}

export function useRealtime(
  sheetId: string | null,
  onEvent: (event: RealtimeEvent) => void,
  tokenProvider: () => Promise<string | null>
): { connected: boolean; sendPresenceUpdate: (activeCell: PresenceActiveCell | null) => void } {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  const socketRef = useRef<WebSocket | null>(null);
  const lastPresenceSignatureRef = useRef("");
  onEventRef.current = onEvent;

  const sendPresenceUpdate = useCallback((activeCell: PresenceActiveCell | null) => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    const signature = activeCell
      ? `${activeCell.row_id}:${activeCell.column_id}:${activeCell.reference || ""}`
      : "none";
    if (signature === lastPresenceSignatureRef.current) return;
    lastPresenceSignatureRef.current = signature;
    socket.send(
      JSON.stringify({
        type: "presence.update",
        active_cell: activeCell
      })
    );
  }, []);

  useEffect(() => {
    if (!sheetId) {
      setConnected(false);
      socketRef.current = null;
      lastPresenceSignatureRef.current = "";
      return;
    }

    let socket: WebSocket | null = null;
    let interval: number | null = null;
    let cancelled = false;

    void tokenProvider()
      .then((token) => {
        if (cancelled) return;
        const tokenQuery = token ? `?token=${encodeURIComponent(token)}` : "";
        socket = new WebSocket(`${WS_BASE_URL}/ws/sheets/${sheetId}${tokenQuery}`);
        socketRef.current = socket;
        socket.onopen = () => {
          lastPresenceSignatureRef.current = "";
          setConnected(true);
        };
        socket.onclose = () => {
          if (socketRef.current === socket) socketRef.current = null;
          setConnected(false);
        };
        socket.onerror = () => setConnected(false);
        socket.onmessage = (message) => {
          onEventRef.current(JSON.parse(message.data) as RealtimeEvent);
        };

        interval = window.setInterval(() => {
          if (socket?.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "ping" }));
          }
        }, 25_000);
      })
      .catch(() => setConnected(false));

    return () => {
      cancelled = true;
      if (interval) {
        window.clearInterval(interval);
      }
      if (socketRef.current === socket) socketRef.current = null;
      closeSocketAfterOpen(socket);
    };
  }, [sheetId, tokenProvider]);

  return { connected, sendPresenceUpdate };
}
