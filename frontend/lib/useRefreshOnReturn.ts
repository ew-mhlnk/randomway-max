'use client';
import { useEffect, useRef } from 'react';

/**
 * Вызывает refresh(), когда человек возвращается в мини-апп:
 * развернул свёрнутое приложение (событие Telegram `activated`, Bot API 8.0+)
 * или вернулся на вкладку (visibilitychange — запасной вариант).
 */
export function useRefreshOnReturn(refresh: () => void, enabled = true) {
  const ref = useRef(refresh);
  ref.current = refresh;

  useEffect(() => {
    if (!enabled) return;
    const tg = window.Telegram?.WebApp as any;
    let last = 0;
    const run = () => {
      const now = Date.now();
      if (now - last < 800) return; // оба события часто приходят разом
      last = now;
      ref.current();
    };
    const onVisible = () => { if (document.visibilityState === 'visible') run(); };

    tg?.onEvent?.('activated', run);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      tg?.offEvent?.('activated', run);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [enabled]);
}

/** Несколько повторных загрузок подряд — пока бот обрабатывает добавление (до ~15 с). */
export function refreshSeveralTimes(refresh: () => void, delays = [1200, 3000, 6000, 10000, 15000]) {
  delays.forEach(ms => setTimeout(refresh, ms));
}
