'use client';
/**
 * Мост MAX → привычный интерфейс window.Telegram.WebApp.
 *
 * Мини-приложение писалось под Telegram и везде обращается к window.Telegram.WebApp
 * (showAlert, showPopup, HapticFeedback, BackButton, initData ...). В MAX то же самое
 * даёт библиотека MAX Bridge (window.WebApp), но набор методов другой: например, окон
 * alert/confirm/popup в ней нет. Здесь мы один раз собираем объект с прежними методами:
 * то, что есть в MAX, вызывается напрямую, а окна рисуются самим приложением.
 */

type PopupButton = { id?: string; type?: 'default' | 'ok' | 'close' | 'cancel' | 'destructive'; text?: string };
type PopupParams = { title?: string; message: string; buttons?: PopupButton[] };

const BTN_TEXT: Record<string, string> = { ok: 'OK', close: 'Закрыть', cancel: 'Отмена' };

let dialogOpen = false;

function dialog(params: PopupParams, onDone?: (id: string) => void) {
  if (typeof document === 'undefined') return;
  if (dialogOpen) { onDone?.(''); return; }
  dialogOpen = true;

  const buttons = (params.buttons && params.buttons.length ? params.buttons : [{ id: 'ok', type: 'ok' }]) as PopupButton[];

  const overlay = document.createElement('div');
  overlay.setAttribute('role', 'dialog');
  Object.assign(overlay.style, {
    position: 'fixed', inset: '0', zIndex: '99999', background: 'rgba(0,0,0,0.6)',
    display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '24px',
  } as CSSStyleDeclaration);

  const box = document.createElement('div');
  Object.assign(box.style, {
    width: '100%', maxWidth: '340px', background: '#1a1a1a', borderRadius: '18px',
    padding: '20px 18px 14px', color: '#fff', fontFamily: 'inherit',
    boxShadow: '0 10px 40px rgba(0,0,0,0.5)', border: '1px solid rgba(255,255,255,0.06)',
  } as CSSStyleDeclaration);

  if (params.title) {
    const h = document.createElement('div');
    h.textContent = params.title;
    Object.assign(h.style, { fontSize: '17px', fontWeight: '700', marginBottom: '8px' });
    box.appendChild(h);
  }
  const p = document.createElement('div');
  p.textContent = params.message;
  Object.assign(p.style, { fontSize: '14px', lineHeight: '1.45', color: 'rgba(255,255,255,0.8)', whiteSpace: 'pre-wrap' });
  box.appendChild(p);

  const row = document.createElement('div');
  Object.assign(row.style, {
    display: 'flex', gap: '8px', marginTop: '16px',
    flexDirection: buttons.length > 2 ? 'column' : 'row',
  });

  const close = (id: string) => {
    overlay.remove();
    dialogOpen = false;
    onDone?.(id);
  };

  buttons.forEach((b, i) => {
    const el = document.createElement('button');
    el.type = 'button';
    el.textContent = b.text || BTN_TEXT[b.type || ''] || 'OK';
    const muted = b.type === 'cancel' || b.type === 'close';
    const danger = b.type === 'destructive';
    Object.assign(el.style, {
      flex: '1', height: '44px', borderRadius: '12px', border: 'none', cursor: 'pointer',
      fontSize: '15px', fontWeight: '600',
      background: muted ? 'rgba(255,255,255,0.08)' : danger ? 'rgba(255,69,58,0.15)' : '#0095FF',
      color: muted ? 'rgba(255,255,255,0.75)' : danger ? '#FF453A' : '#fff',
    });
    el.onclick = () => close(b.id ?? String(i));
    row.appendChild(el);
  });
  box.appendChild(row);
  overlay.appendChild(box);
  overlay.onclick = (e) => { if (e.target === overlay) close(''); };
  document.body.appendChild(overlay);
}

function safe<T extends (...a: any[]) => any>(fn: T | undefined): T {
  return ((...args: any[]) => { try { return fn?.(...args); } catch { /* метод не поддерживается */ } }) as T;
}

/** Ссылки t.me (оставшиеся от Telegram-версии) превращаем в ссылки MAX. */
function toMaxUrl(url: string): string {
  return url.replace(/^https?:\/\/t\.me\//, 'https://max.ru/');
}

export function installTelegramShim() {
  if (typeof window === 'undefined') return;
  const w = window as any;
  if (w.Telegram?.WebApp?.__max) return;
  const m = w.WebApp;
  if (!m) return;

  const haptic = m.HapticFeedback || {};
  const back = m.BackButton || {};

  const shim = {
    __max: true,
    get initData(): string { return m.initData || ''; },
    get initDataUnsafe(): any { return m.initDataUnsafe || {}; },
    get platform(): string { return m.platform || 'unknown'; },
    get version(): string { return m.version || ''; },
    colorScheme: 'dark',
    isFullscreen: false,
    ready: safe(m.ready?.bind(m)),
    expand: () => {},
    exitFullscreen: () => {},
    isVersionAtLeast: () => false,
    onEvent: () => {},
    offEvent: () => {},

    showAlert(message: string, cb?: () => void) {
      dialog({ message, buttons: [{ id: 'ok', type: 'ok' }] }, () => cb?.());
    },
    showConfirm(message: string, cb?: (ok: boolean) => void) {
      dialog({ message, buttons: [{ id: 'cancel', type: 'cancel' }, { id: 'ok', type: 'ok' }] },
        id => cb?.(id === 'ok'));
    },
    showPopup(params: PopupParams, cb?: (id: string) => void) {
      dialog(params, id => cb?.(id));
    },

    openTelegramLink(url: string) {
      const u = toMaxUrl(url);
      try {
        if (u.startsWith('https://max.ru/')) m.openMaxLink(u);
        else m.openLink(u);
      } catch { window.open(u, '_blank'); }
    },
    openLink(url: string) {
      try { m.openLink(url); } catch { window.open(url, '_blank'); }
    },
    close() {
      try { m.close?.(); } catch { /* в MAX закрытие может быть недоступно */ }
    },

    HapticFeedback: {
      impactOccurred: safe(haptic.impactOccurred?.bind(haptic)),
      notificationOccurred: safe(haptic.notificationOccurred?.bind(haptic)),
      selectionChanged: safe(haptic.selectionChanged?.bind(haptic)),
    },
    BackButton: {
      show: safe(back.show?.bind(back)),
      hide: safe(back.hide?.bind(back)),
      onClick: safe(back.onClick?.bind(back)),
      offClick: safe(back.offClick?.bind(back)),
      get isVisible() { return !!back.isVisible; },
    },
  };

  w.Telegram = { WebApp: shim };
}

/** Открыть ссылку max.ru внутри MAX (чат, канал, бот), остальные — во внешнем браузере. */
export function openMaxUrl(url: string) {
  installTelegramShim();
  const tg = (window as any).Telegram?.WebApp;
  if (tg) tg.openTelegramLink(url);
  else window.open(url, '_blank');
}
