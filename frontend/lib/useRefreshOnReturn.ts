'use client';
import { useEffect, useRef } from 'react';

/**
 * Вызывает refresh(), когда человек возвращается в мини-апп
 * (вкладка/приложение снова стало видимым или окно получило фокус).
 */
export function useRefreshOnReturn(refresh: () => void, enabled = true) {
  const ref = useRef(refresh);
  ref.current = refresh;

  useEffect(() => {
    if (!enabled) return;
    let last = 0;
    const run = () => {
      const now = Date.now();
      if (now - last < 800) return; // оба события часто приходят разом
      last = now;
      ref.current();
    };
    const onVisible = () => { if (document.visibilityState === 'visible') run(); };

    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('focus', run);
    return () => {
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('focus', run);
    };
  }, [enabled]);
}

/** Несколько повторных загрузок подряд — пока бот обрабатывает добавление. */
export function refreshSeveralTimes(refresh: () => void, delays = [1200, 3000, 6000, 10000, 15000]) {
  delays.forEach(ms => setTimeout(refresh, ms));
}
