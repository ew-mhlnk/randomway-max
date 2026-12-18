'use client';
import { errorText } from '@/lib/apiError';
import { useEffect, useState, useRef, useCallback } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useTelegram } from '@/app/providers/TelegramProvider';
import { useRefreshOnReturn } from '@/lib/useRefreshOnReturn';

// === ДОБАВЬ ВОТ ЭТОТ БЛОК ===
declare global {
  interface Window {
    Telegram?: any;
  }
}
// ===========================

const API = 'https://api.randomway.pro/api/v1';
const BOT  = process.env.NEXT_PUBLIC_BOT_USERNAME   || 'randomwaybot';
const APP  = process.env.NEXT_PUBLIC_APP_SHORT_NAME || 'randomway';

/** Ссылки на каналы/бусты открываем внутри Telegram, а не во внешнем браузере. */
function openInTelegram(e: React.MouseEvent, url?: string | null) {
  e.preventDefault();
  if (!url || url === '#') {
    window.Telegram?.WebApp?.showAlert('Ссылка на канал недоступна. Попросите организатора проверить права бота в канале.');
    return;
  }
  const tg = window.Telegram?.WebApp as any;
  if (!tg) { window.open(url, '_blank'); return; }
  if (/^(https?:\/\/)?(t\.me|telegram\.me)\//i.test(url) || url.startsWith('tg://')) tg.openTelegramLink(url);
  else tg.openLink(url);
}

const EFFECTS = [
  '/mascots/1.webp',
  '/mascots/2.webp',
  '/mascots/3.webp',
  '/mascots/4.webp',
];

// ── БАГ 4 ИСПРАВЛЕН: реферальная ссылка должна вести через /start бота,
// а не через Mini App short name напрямую
// Формат: https://t.me/BOT?start=gw_ID_ref_CODE  (открывает бота, бот редиректит в МА)
// Но так как у нас Mini App — используем tg://resolve с startapp параметром
function makeRefLink(id: string, refCode: string): string {
  return `https://t.me/${BOT}/${APP}?startapp=gw_${id}_ref_${refCode}`;
}

type Screen = 'initial' | 'loading' | 'captcha' | 'checking' | 'missing' | 'joined' | 'done' | 'not_started' | 'error';
type BoostTab = 'boosts' | 'invites';

interface GWInfo {
  title: string; status: string; use_captcha: boolean; mascot_id?: string;
  use_boosts: boolean; use_invites: boolean; boost_url?: string; max_invites?: number;
  end_date?: string; start_date?: string | null;
}
interface PInfo {
  referral_code: string; invite_count: number;
  has_boosted: boolean; boost_count: number;
}

function formatCountdown(endDate: string): string {
  const diff = Math.max(0, new Date(endDate).getTime() - Date.now());
  const totalMins = Math.floor(diff / 60000);
  const h   = Math.floor(totalMins / 60);
  const min = totalMins % 60;
  if (h === 0) return `${min} мин`;
  return `${h} ч ${min} мин`;
}

export default function JoinPage() {
  const params  = useParams();
  const router  = useRouter();
  const id      = params?.id as string;
  const { initData, haptic } = useTelegram();

  const [screen, setScreen]   = useState<Screen>('initial');
  const [gw, setGw]           = useState<GWInfo | null>(null);
  const [part, setPart]       = useState<PInfo | null>(null);
  const [missing, setMissing] = useState<any[]>([]);
  const [refCode, setRefCode] = useState<string | null>(null);
  const [boostOpen, setBoostOpen]         = useState(false);
  const [activeTab, setActiveTab]         = useState<BoostTab>('boosts');
  const [checkingBoost, setCheckingBoost] = useState(false);
  const [countdown, setCountdown]         = useState('');
  const [sparkles, setSparkles] = useState<
    Array<{ id: number; src: string; top: number; left: number; size: number; rot: number }>
  >([]);
  const [loadingText, setLoadingText]     = useState('Загружаем...');
  const [TurnstileComp, setTurnstileComp] = useState<any>(null);
  const turnstileRef = useRef<any>(null);
  const siteKey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || '';

  // Эффект для меняющегося текста загрузки
  useEffect(() => {
    if (screen === 'loading' || screen === 'checking') {
      const texts =[
        'Проверяем условия...',
        'Ещё чуть-чуть...',
        'Считаем звёзды...',
        'Почти готово...'
      ];
      let i = 0;
      setLoadingText(texts[0]);
      const interval = setInterval(() => {
        i = (i + 1) % texts.length;
        setLoadingText(texts[i]);
      }, 1500);
      return () => clearInterval(interval);
    }
  }, [screen]);

  // Загружаем Turnstile лениво
  useEffect(() => {
    if (screen === 'captcha' && !TurnstileComp) {
      import('@marsidev/react-turnstile').then(m => setTurnstileComp(() => m.Turnstile));
    }
  }, [screen]);

  // ── БАГ 4: читаем ref из start_param ──────────────────────────────────────
  useEffect(() => {
    const tg  = window.Telegram?.WebApp;
    const sp  = (tg?.initDataUnsafe as any)?.start_param || '';
    // Формат: gw_ID_ref_CODE
    if (sp.includes('_ref_')) {
      setRefCode(sp.split('_ref_')[1]);
    }
  }, []);

  // Загрузка данных розыгрыша
  useEffect(() => {
    if (!id) return;
    setScreen('loading');
    fetch(`${API}/giveaways/${id}/public`)
      .then(r => { if (!r.ok) throw new Error(); return r.json(); })
      .then(data => {
        setGw(data);
        if (['completed', 'finalizing', 'cancelled'].includes(data.status)) {
          setScreen('done');
        } else if (['pending', 'pending_confirmation'].includes(data.status)) {
          setScreen('not_started');
        }
        // doJoin вызовем после того как initData будет готов
      })
      .catch(() => setScreen('error'));
  }, [id]);

  // Как только есть и gw и initData — пробуем войти
  useEffect(() => {
    if (gw && initData && screen === 'loading') {
      doJoin(null);
    }
  }, [gw, initData]);

  // Таймер обратного отсчёта
  useEffect(() => {
    if (!gw?.end_date) return;
    const tick = () => setCountdown(formatCountdown(gw.end_date!));
    tick();
    const t = setInterval(tick, 30000);
    return () => clearInterval(t);
  }, [gw?.end_date]);

  // Искры вокруг маскота — идут постоянно, без вибрации
  useEffect(() => {
    if (screen !== 'joined') return;
    let timer: ReturnType<typeof setTimeout>;

    const spawn = () => {
      const src = EFFECTS[Math.floor(Math.random() * EFFECTS.length)];
      const angle = Math.random() * Math.PI * 2;
      const radius = 100 + Math.random() * 50;
      const size = 30 + Math.random() * 30;
      const left = 140 + Math.cos(angle) * radius - size / 2;
      const top  = 140 + Math.sin(angle) * radius - size / 2;
      const id = Date.now() + Math.random();
      const rot = Math.random() * 60 - 30;

      setSparkles(prev => [...prev, { id, src, top, left, size, rot }]);
      setTimeout(() => setSparkles(prev => prev.filter(x => x.id !== id)), 1800);
      timer = setTimeout(spawn, 500 + Math.random() * 700);
    };

    timer = setTimeout(spawn, 400);
    return () => clearTimeout(timer);
  }, [screen]);

  // Короткий залп вибрации при входе на экран — привлекает внимание и затихает
  useEffect(() => {
    if (screen !== 'joined') return;
    let pulses = 0;
    const MAX_PULSES = 7;                    // сколько раз вибрнуть
    const interval = setInterval(() => {
      haptic?.impactOccurred('light');
      pulses++;
      if (pulses >= MAX_PULSES) clearInterval(interval);
    }, 400);                                 // каждые 0.4с
    return () => clearInterval(interval);
  }, [screen, haptic]);

  const doJoin = useCallback(async (token: string | null) => {
    if (!initData || !id) return;
    setScreen('checking');
    try {
      // Искусственная пауза для плавности UI (опционально)
      await new Promise(r => setTimeout(r, 600)); 

      const res = await fetch(`${API}/giveaways/${id}/join`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${initData}` },
        body: JSON.stringify({ ref_code: refCode, captcha_token: token }),
      });
      const data = await res.json();

      if (!res.ok) {
        if (gw?.use_captcha && errorText(data, '').includes('Капча')) {
          setScreen('captcha');
          setTimeout(() => turnstileRef.current?.reset(), 400);
        } else {
          window.Telegram?.WebApp.showAlert(errorText(data));
          // Раньше тут был экран 'initial' — а он рисует только крутилку, и человек застревал.
          setScreen(missing.length > 0 ? 'missing' : 'error');
        }
        return;
      }

      if (data.status === 'missing_subscriptions') {
        setMissing(data.channels);
        setScreen('missing');
        haptic?.notificationOccurred('warning');
        return;
      }

      setPart(data.participant);
      if (data.giveaway) setGw(prev => ({ ...prev!, ...data.giveaway }));
      setScreen('joined');

      // 🎵 "Играющая" вибрация
      haptic?.notificationOccurred('success');
      setTimeout(() => haptic?.impactOccurred('light'),  100);
      setTimeout(() => haptic?.impactOccurred('medium'), 220);
      setTimeout(() => haptic?.impactOccurred('light'),  380);
      setTimeout(() => haptic?.impactOccurred('heavy'),  520);

    } catch {
      window.Telegram?.WebApp.showAlert('Ошибка соединения');
      if (gw?.use_captcha) setScreen('captcha');
      else setScreen('error');
    }
  }, [initData, id, refCode, gw]);

  // Подписался в канале и вернулся в приложение — проверяем подписку сам, без лишнего нажатия
  useRefreshOnReturn(() => { if (screen === 'missing') doJoin(null); }, screen === 'missing');

  const checkBoost = async () => {
    if (!initData || !id || checkingBoost) return;
    setCheckingBoost(true);
    haptic?.impactOccurred('medium');
    try {
      const res  = await fetch(`${API}/giveaways/${id}/check-boost`, {
        method: 'POST', headers: { Authorization: `Bearer ${initData}` },
      });
      const data = await res.json();
      if (res.ok) {
        setPart(p => p ? { ...p, has_boosted: true, boost_count: data.boost_count ?? p.boost_count } : p);
        haptic?.notificationOccurred('success');
      } else {
        window.Telegram?.WebApp.showAlert(errorText(data, 'Бусты не найдены'));
      }
    } finally { setCheckingBoost(false); }
  };

  const shareInvite = () => {
    if (!part?.referral_code) return;
    const link = makeRefLink(id, part.referral_code);
    haptic?.impactOccurred('medium');
    window.Telegram?.WebApp.openTelegramLink(
      `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent('🎁 Участвуй в розыгрыше!')}`
    );
  };

  const copyInvite = async () => {
    if (!part?.referral_code) return;
    const link = makeRefLink(id, part.referral_code);
    try { await navigator.clipboard.writeText(link); } catch {}
    haptic?.notificationOccurred('success');
    window.Telegram?.WebApp.showAlert('Ссылка скопирована!');
  };

  const mascotSrc = gw?.mascot_id ? `/mascots/${gw.mascot_id}.webp` : '/mascots/1-duck.webp';

  // ── БАГ 5: единый легкий экран загрузки (без утки, чтобы не моргало) ───────
  if (screen === 'initial' || screen === 'loading' || screen === 'checking') return (
    <div style={{
      minHeight: '100vh', background: '#0B0B0B', display: 'flex', flexDirection: 'column',
      alignItems: 'center', justifyItems: 'center', justifyContent: 'center', gap: 24, padding: '0 24px',
    }}>
      {/* Анимированный маскот */}
      <div className="animate-pulse" style={{
          width: 140, height: 140, borderRadius: 32, overflow: 'hidden',
          background: '#1A1A1C', border: '2px solid rgba(0,149,255,0.3)',
          boxShadow: '0 0 30px rgba(0,149,255,0.15)',
      }}>
        <img src={mascotSrc} alt="mascot" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      </div>
      <p style={{ fontSize: 16, color: 'rgba(255,255,255,0.8)', textAlign: 'center', fontWeight: 500, minHeight: 24 }}>
        {loadingText}
      </p>
    </div>
  );

  // ── CAPTCHA ───────────────────────────────────────────────────────────────
  if (screen === 'captcha') return (
    <div style={{ minHeight: '100vh', background: '#0B0B0B', display: 'flex',
      flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
      padding: '0 24px', textAlign: 'center' }}>
      <span style={{ fontSize: 56, marginBottom: 16 }}>🤖</span>
      <h2 style={{ fontSize: 22, fontWeight: 700, color: '#fff', marginBottom: 8 }}>
        Защита от ботов
      </h2>
      <p style={{ fontSize: 14, color: '#7D7D7D', marginBottom: 28 }}>
        Подтвердите, что вы человек.
      </p>
      <div style={{ background: 'rgba(255,255,255,0.04)', padding: 10, borderRadius: 18,
        border: '1px solid rgba(255,255,255,0.08)', minHeight: 65, minWidth: 300,
        display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        {TurnstileComp && siteKey
          ? <TurnstileComp ref={turnstileRef} siteKey={siteKey}
              onSuccess={(token: string) => { haptic?.impactOccurred('medium'); doJoin(token); }}
              options={{ theme: 'dark' }} />
          : <span style={{ color: '#7D7D7D', fontSize: 13 }}>Загрузка...</span>}
      </div>
    </div>
  );

  // ── MISSING SUBSCRIPTIONS ─────────────────────────────────────────────────
  if (screen === 'missing') return (
    <div style={{ minHeight: '100vh', background: '#0B0B0B',
      display: 'flex', flexDirection: 'column', padding: '0 16px' }}>
      <div style={{ textAlign: 'center', paddingTop: 60, paddingBottom: 24 }}>
        <span style={{ fontSize: 56, display: 'block', marginBottom: 16 }}>👀</span>
        <h2 style={{ fontSize: 22, fontWeight: 700, color: '#fff', marginBottom: 8 }}>
          Почти готово!
        </h2>
        <p style={{ fontSize: 14, color: '#7D7D7D' }}>
          Подпишитесь на каналы для участия:
        </p>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, flex: 1 }}>
        {missing.map((ch, i) => (
          <a key={i} href={ch.url}
            onClick={e => { haptic?.impactOccurred('light'); openInTelegram(e, ch.url); }}
            style={{ background: '#2E2F33', borderRadius: 22, padding: '16px',
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              textDecoration: 'none' }}>
            <span style={{ fontSize: 15, fontWeight: 500, color: '#fff' }}>{ch.title}</span>
            <span style={{ background: 'rgba(0,149,255,0.15)',
              border: '1px solid rgba(0,149,255,0.3)', color: '#0095FF',
              padding: '6px 16px', borderRadius: 20, fontSize: 13, fontWeight: 600 }}>
              Подписаться
            </span>
          </a>
        ))}
      </div>
      <div style={{ padding: '16px 0 36px' }}>
        <button onClick={() => { haptic?.impactOccurred('medium'); doJoin(null); }}
          className="animated-border-btn"
          style={{ width: '100%', height: 62, borderRadius: 30, color: '#fff',
            fontWeight: 600, fontSize: 17, cursor: 'pointer', border: 'none' }}>
          Я подписался — проверить ✓
        </button>
      </div>
    </div>
  );

  // ── DONE ──────────────────────────────────────────────────────────────────
  const fmtDate = (iso?: string | null) =>
    iso ? new Date(iso).toLocaleString('ru', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) : '';

  const infoScreen = (icon: string, title: string, text: string, action?: { label: string; onClick: () => void }) => (
    <div style={{ minHeight: '100vh', background: '#0B0B0B', display: 'flex',
      flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
      padding: '0 24px', textAlign: 'center' }}>
      <span style={{ fontSize: 64, marginBottom: 20, opacity: 0.8 }}>{icon}</span>
      <h2 style={{ fontSize: 22, fontWeight: 700, color: '#fff', marginBottom: 8 }}>{title}</h2>
      <p style={{ fontSize: 14, color: '#7D7D7D', lineHeight: 1.6, marginBottom: 32 }}>{text}</p>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, width: '100%', maxWidth: 320 }}>
        {action && (
          <button onClick={action.onClick}
            style={{ padding: '14px 32px', borderRadius: 22, background: '#0095FF', border: 'none',
              color: '#fff', fontSize: 15, fontWeight: 600, cursor: 'pointer' }}>
            {action.label}
          </button>
        )}
        <button onClick={() => window.Telegram?.WebApp.close()}
          style={{ padding: '14px 32px', borderRadius: 22, background: '#2E2F33',
            border: '1px solid rgba(255,255,255,0.08)', color: '#fff', fontSize: 15, cursor: 'pointer' }}>
          Закрыть
        </button>
      </div>
    </div>
  );

  if (screen === 'not_started') return infoScreen(
    '⏳', 'Розыгрыш ещё не начался',
    gw?.start_date
      ? `Участвовать можно будет с ${fmtDate(gw.start_date)}. Откройте эту ссылку снова в это время.`
      : 'Организатор ещё не запустил розыгрыш. Загляните чуть позже.',
  );

  if (screen === 'error') return infoScreen(
    '⚠️', 'Не получилось открыть розыгрыш',
    'Возможно, ссылка неверная, розыгрыш удалён или пропала связь.',
    { label: 'Попробовать снова', onClick: () => window.location.reload() },
  );

  if (screen === 'done') {
    if (gw?.status === 'finalizing') return infoScreen(
      '🎲', 'Подводим итоги', 'Бот проверяет подписки и выбирает победителей. Обычно это занимает пару минут.',
      { label: 'Обновить', onClick: () => window.location.reload() },
    );
    if (gw?.status === 'cancelled') return infoScreen(
      '🚫', 'Розыгрыш отменён', 'Организатор отменил этот розыгрыш.',
    );
    return infoScreen(
      '🏁', 'Розыгрыш завершён', 'Итоги уже подведены. Посмотреть победителей можно в боте.',
      { label: 'Посмотреть результаты', onClick: () =>
          window.Telegram?.WebApp.openTelegramLink(`https://t.me/${BOT}?start=checklot${id}`) },
    );
  }

  // ── JOINED ────────────────────────────────────────────────────────────────
  if (screen === 'joined' && part && gw) {
    // Раздельные множители:
    // Те же правила, что при выборе победителя на сервере (services/draw.py)
    const invLimit   = gw.max_invites ?? 10;
    const boostMult  = gw.use_boosts  ? Math.min(part.boost_count, 10) : 0;
    const inviteMult = gw.use_invites ? Math.min(part.invite_count, invLimit) : 0;
    const totalMult  = 1 + boostMult + inviteMult; // Общий множитель
    
    const hasExt  = gw.use_boosts || gw.use_invites;
    const boostMax = 10;
    const invMax   = gw.max_invites ?? 10;

    return (
      <div style={{ minHeight: '100vh', background: '#0B0B0B', display: 'flex',
        flexDirection: 'column', alignItems: 'center', overflowX: 'hidden' }}>
        <style>{`
          .gw-gradient-text {
            background: linear-gradient(90deg,#0095FF 0%,#FF09D2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
          }
          @keyframes sparkle-pop {
            0%   { opacity: 0; transform: scale(0.3) rotate(var(--r, 0deg)); }
            20%  { opacity: 1; transform: scale(1)   rotate(var(--r, 0deg)); }
            65%  { opacity: 1; transform: scale(1.05) rotate(var(--r, 0deg)); }
            100% { opacity: 0; transform: scale(1.35) rotate(var(--r, 0deg)); }
          }
        `}</style>

        {/* Заголовок */}
        <div style={{ width: '100%', padding: '48px 24px 0', textAlign: 'center' }}>
          <p style={{ fontSize: 16, color: 'rgba(255,255,255,0.55)', marginBottom: 6 }}>
            вы участвуете в розыгрыше
          </p>
          <p style={{ fontSize: 22, fontWeight: 700, color: '#fff', lineHeight: 1.3 }}>
            {gw.title}
          </p>
        </div>

        {/* Таймер */}
        <div style={{ padding: '28px 24px 0', textAlign: 'center' }}>
          <p style={{ fontSize: 13, color: '#7D7D7D', marginBottom: 4 }}>
            результаты розыгрыша через...
          </p>
          <p className="gw-gradient-text"
            style={{ fontSize: 44, fontWeight: 800, letterSpacing: '-1px', lineHeight: 1 }}>
            {countdown || '—'}
          </p>
        </div>

        {/* Маскот + искры вокруг */}
        <div style={{ marginTop: 28, position: 'relative', width: 280, height: 280,
          display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          {/* Сам маскот */}
          <div style={{ width: 210, height: 210, borderRadius: 32,
            overflow: 'hidden', position: 'relative' }}>
            <img src={mascotSrc} alt="mascot"
              style={{ width: '100%', height: '100%', objectFit: 'cover' }}
              draggable={false} />
            <div style={{ position: 'absolute', inset: 0, borderRadius: 32,
              boxShadow: 'inset 0 0 40px rgba(0,0,0,0.3)', pointerEvents: 'none' }} />
          </div>
          {/* Слой искр поверх — НЕ обрезается, потому что вне маскота */}
          {sparkles.map(s => (
            <img key={s.id} src={s.src} alt=""
              style={{
                position: 'absolute', top: s.top, left: s.left,
                width: s.size, height: s.size, objectFit: 'contain',
                pointerEvents: 'none', zIndex: 5,
                animation: 'sparkle-pop 1.8s ease-in-out forwards',
                filter: 'drop-shadow(0 0 10px rgba(255,255,255,0.3))',
                '--r': `${s.rot}deg`,
              } as React.CSSProperties}
            />
          ))}
        </div>

        {/* Текст */}
        <div style={{ marginTop: 18, textAlign: 'center', padding: '0 32px' }}>
          <p style={{ fontSize: 20, fontWeight: 600, color: '#fff', lineHeight: 1.35 }}>
            Вы можете увеличить<br />свои шансы на победу
          </p>
        </div>

        {/* Кнопка */}
        {hasExt && (
          <div style={{ width: '100%', padding: '24px 16px 48px' }}>
            <button onClick={() => { haptic?.impactOccurred('medium'); setBoostOpen(true); }}
              className="animated-border-btn"
              style={{ width: '100%', height: 62, borderRadius: 30, color: '#fff',
                fontWeight: 600, fontSize: 17, cursor: 'pointer' }}>
              Увеличить шансы ⚡
            </button>
          </div>
        )}

        {/* ── BOTTOM SHEET ─────────────────────────────────────────────── */}
        {boostOpen && (
          <>
            <div onClick={() => setBoostOpen(false)}
              style={{ position: 'fixed', inset: 0, zIndex: 9998,
                background: 'rgba(0,0,0,0.70)', backdropFilter: 'blur(8px)',
                WebkitBackdropFilter: 'blur(8px)' }} />

            <div style={{ position: 'fixed', bottom: 0, left: 0, right: 0, zIndex: 9999,
              background: '#111113', borderRadius: '28px 28px 0 0',
              border: '1px solid rgba(255,255,255,0.09)', borderBottom: 'none',
              maxHeight: '90vh', display: 'flex', flexDirection: 'column' }}>

              {/* Handle */}
              <div style={{ display: 'flex', justifyContent: 'center', padding: '10px 0 0' }}>
                <div style={{ width: 36, height: 4, borderRadius: 2,
                  background: 'rgba(255,255,255,0.15)' }} />
              </div>

              {/* Close */}
              <div style={{ display: 'flex', justifyContent: 'flex-end', padding: '6px 16px 0' }}>
                <button onClick={() => setBoostOpen(false)}
                  style={{ width: 28, height: 28, borderRadius: '50%',
                    background: 'rgba(255,255,255,0.08)',
                    border: '1px solid rgba(255,255,255,0.12)',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    cursor: 'pointer', color: 'rgba(255,255,255,0.6)', fontSize: 14 }}>✕</button>
              </div>

              {/* Мультипликатор-пилюля */}
              <div style={{ display: 'flex', justifyContent: 'center', padding: '12px 0 0' }}>
                <div style={{ height: 56, paddingInline: 28, borderRadius: 28, minWidth: 130,
                  background: 'linear-gradient(90deg,#0095FF 0%,#FF09D2 100%)',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10 }}>
                  {totalMult <= 1 ? (
                    <>
                      <span style={{ fontSize: 36, fontWeight: 800, color: '#fff' }}>0</span>
                      <img src="/mascots/hz.webp" alt=""
                        style={{ width: 36, height: 36, objectFit: 'contain' }} />
                    </>
                  ) : (
                    <>
                      <span style={{ fontSize: 34, fontWeight: 800, color: '#fff' }}>×{totalMult}</span>
                      <img src="/mascots/fire.webp" alt=""
                        style={{ width: 32, height: 32, objectFit: 'contain' }} />
                    </>
                  )}
                </div>
              </div>

              {/* Табы */}
              <div style={{ display: 'flex', gap: 8, padding: '18px 16px 0' }}>
                {(['boosts', 'invites'] as BoostTab[]).map(tab => (
                  <button key={tab}
                    onClick={() => { haptic?.selectionChanged(); setActiveTab(tab); }}
                    style={{ flex: 1, height: 40, borderRadius: 30, cursor: 'pointer',
                      fontWeight: 600, fontSize: 14, transition: 'all 0.15s',
                      background: activeTab === tab
                        ? 'linear-gradient(90deg,#0095FF 0%,#FF09D2 100%)'
                        : 'rgba(255,255,255,0.07)',
                      border: activeTab === tab ? 'none' : '1px solid rgba(255,255,255,0.10)',
                      color: activeTab === tab ? '#fff' : 'rgba(255,255,255,0.55)' }}>
                    {tab === 'boosts' ? '⚡ Бусты' : '👥 Инвайты'}
                  </button>
                ))}
              </div>

              {/* Контент */}
              <div style={{ flex: 1, overflowY: 'auto', padding: '20px 16px 40px' }}>

                {/* Бусты */}
                {activeTab === 'boosts' && gw.use_boosts && (
                  <div>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginBottom: 12 }}>
                      <span style={{ fontSize: 32, fontWeight: 800, color: '#fff' }}>
                        {part.boost_count}
                      </span>
                      <span style={{ fontSize: 18, color: 'rgba(255,255,255,0.35)', fontWeight: 600 }}>
                        /{boostMax}
                      </span>
                      <span style={{ fontSize: 16, color: 'rgba(255,255,255,0.55)', marginLeft: 4 }}>
                        бустов
                      </span>
                    </div>
                    <div style={{ height: 6, background: 'rgba(255,255,255,0.08)',
                      borderRadius: 3, marginBottom: 16, overflow: 'hidden' }}>
                      <div style={{ height: '100%', borderRadius: 3, transition: 'width 0.4s',
                        background: 'linear-gradient(90deg,#0095FF,#FF09D2)',
                        width: `${(part.boost_count / boostMax) * 100}%` }} />
                    </div>
                    <p style={{ fontSize: 14, color: 'rgba(255,255,255,0.45)', lineHeight: 1.6,
                      marginBottom: 24 }}>
                      Подари буст каналу — получи дополнительный билет за каждый буст.
                      Твой бонус от бустов: +{boostMult} шансов победить!
                    </p>
                    <a href={gw.boost_url || '#'}
                      onClick={e => { haptic?.impactOccurred('medium'); openInTelegram(e, gw.boost_url); }}
                      className="animated-border-btn"
                      style={{ display: 'flex', alignItems: 'center', justifyContent: 'center',
                        height: 58, borderRadius: 30, color: '#fff', fontWeight: 600,
                        fontSize: 17, textDecoration: 'none', marginBottom: 12 }}>
                      ⚡ Буст канала
                    </a>
                    <button onClick={checkBoost} disabled={checkingBoost}
                      style={{ width: '100%', height: 52, borderRadius: 30,
                        background: 'transparent', border: '2px dashed rgba(255,255,255,0.20)',
                        color: checkingBoost ? '#7D7D7D' : 'rgba(255,255,255,0.7)',
                        fontSize: 15, fontWeight: 600,
                        cursor: checkingBoost ? 'not-allowed' : 'pointer',
                        transition: 'all 0.15s' }}>
                      {checkingBoost ? 'Проверяем...' : 'Проверить бусты'}
                    </button>
                  </div>
                )}

                {/* Инвайты */}
                {activeTab === 'invites' && gw.use_invites && (
                  <div>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginBottom: 12 }}>
                      <span style={{ fontSize: 32, fontWeight: 800, color: '#fff' }}>
                        {part.invite_count}
                      </span>
                      <span style={{ fontSize: 18, color: 'rgba(255,255,255,0.35)', fontWeight: 600 }}>
                        /{invMax}
                      </span>
                      <span style={{ fontSize: 16, color: 'rgba(255,255,255,0.55)', marginLeft: 4 }}>
                        приглашений
                      </span>
                    </div>
                    <div style={{ height: 6, background: 'rgba(255,255,255,0.08)',
                      borderRadius: 3, marginBottom: 16, overflow: 'hidden' }}>
                      <div style={{ height: '100%', borderRadius: 3, transition: 'width 0.4s',
                        background: 'linear-gradient(90deg,#0095FF,#FF09D2)',
                        width: `${Math.min((part.invite_count / invMax) * 100, 100)}%` }} />
                    </div>
                    <p style={{ fontSize: 14, color: 'rgba(255,255,255,0.45)', lineHeight: 1.6,
                      marginBottom: 24 }}>
                      Пригласи друга — получи дополнительный билет, если он подпишется на канал!
                      Твой бонус от друзей: +{inviteMult} шансов победить!
                    </p>
                    <button onClick={copyInvite}
                      style={{ width: '100%', padding: '14px 16px', borderRadius: 18,
                        marginBottom: 16, background: 'rgba(255,255,255,0.04)',
                        border: '1.5px dashed rgba(255,255,255,0.15)',
                        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                        cursor: 'pointer' }}>
                      <span style={{ fontSize: 12, color: 'rgba(255,255,255,0.4)',
                        fontFamily: 'monospace', overflow: 'hidden', textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap', maxWidth: '78%' }}>
                        t.me/{BOT}/{APP}?startapp=gw_{id}_ref_{part.referral_code}
                      </span>
                      <span style={{ fontSize: 11, color: '#0095FF', fontWeight: 700,
                        flexShrink: 0, marginLeft: 8 }}>
                        Копировать
                      </span>
                    </button>
                    <div style={{ display: 'flex', gap: 10 }}>
                      <button onClick={copyInvite}
                        style={{ flex: 1, height: 52, borderRadius: 30, background: '#2990FF',
                          border: 'none', color: '#fff', fontSize: 15, fontWeight: 600,
                          cursor: 'pointer' }}>
                        📋 Копировать
                      </button>
                      <button onClick={shareInvite}
                        style={{ flex: 1, height: 52, borderRadius: 30, background: '#2990FF',
                          border: 'none', color: '#fff', fontSize: 15, fontWeight: 600,
                          cursor: 'pointer' }}>
                        ↗ Поделиться
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    );
  }

  return null;
}