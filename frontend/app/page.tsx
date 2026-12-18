'use client';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useTelegram } from './providers/TelegramProvider';
import { useGiveawayStore } from '@/store/useGiveawayStore';
import { NEWS_URL } from '@/lib/config';

export default function Dashboard() {
  const { haptic, isLoading } = useTelegram();
  const router = useRouter();
  const [role, setRole] = useState<'participant' | 'creator'>('creator');
  const [isRedirecting, setIsRedirecting] = useState(false);
  const draft = useGiveawayStore();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  // Незаконченный черновик: человек ушёл в бота (пост/канал) или закрыл приложение посреди создания
  // (пост на шаге 1 выбирается автоматически, поэтому сам по себе черновиком не считается)
  const hasDraft = mounted && !!draft.lastStep
    && (!!draft.title.trim() || draft.lastStep !== '/create/step-1');

  // Параметр запуска: из поста розыгрыша (gw_...) или из кнопки бота «вернуться в приложение» (p_...)
  useEffect(() => {
    const tg = window.Telegram?.WebApp;
    const startParam: string = (tg?.initDataUnsafe as any)?.start_param || '';
    let target = '';
    const gw = startParam.match(/^gw_(\d+)/);
    const create = startParam.match(/^p_create1(?:_tpl(\d+))?$/);
    if (gw) target = `/join/${gw[1]}`;
    else if (/^p_templates(_tpl\d+)?$/.test(startParam)) target = '/templates';
    else if (startParam === 'p_giveaways') target = '/giveaways';
    else if (create) target = '/create/step-1' + (create[1] ? `?tpl=${create[1]}` : '');
    if (!target) return;
    // Один и тот же запуск не перекидывает повторно (например, при возврате «Назад» на главную)
    const key = `rw_start_${startParam}_${(tg?.initDataUnsafe as any)?.auth_date || ''}`;
    try { if (sessionStorage.getItem(key)) return; sessionStorage.setItem(key, '1'); } catch { /* без хранилища */ }
    setIsRedirecting(true);
    router.replace(target);
  }, [router]);

  const handleNewsClick = (e: React.MouseEvent) => {
    e.preventDefault();
    haptic?.impactOccurred('light');
    window.Telegram?.WebApp?.openTelegramLink(NEWS_URL);
  };

  if (isLoading || isRedirecting) {
    return (
      <div className="min-h-screen bg-[#0B0B0B] flex flex-col items-center justify-center">
        <div className="w-12 h-12 border-4 border-[#0095FF] border-t-transparent rounded-full animate-spin"></div>
      </div>
    );
  }

  return (
    <main className="min-h-screen flex flex-col p-4 pt-6 gap-5 bg-[#0B0B0B]">
      {/* ── ПЕРЕКЛЮЧАТЕЛЬ ─────────────────────────────────────────────── */}
      <div className="flex justify-center">
        <div className="flex bg-[#161616] p-1 rounded-xl">
          <button
            onClick={() => { haptic?.selectionChanged(); setRole('participant'); }}
            className={`px-6 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
              role === 'participant'
                ? 'bg-[#1e1e1e] text-white shadow-sm'
                : 'text-gray-500 hover:text-gray-300'
            }`}
          >
            Участник
          </button>
          <button
            onClick={() => { haptic?.selectionChanged(); setRole('creator'); }}
            className={`px-6 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
              role === 'creator'
                ? 'bg-[#1e1e1e] text-white shadow-sm'
                : 'text-gray-500 hover:text-gray-300'
            }`}
          >
            Создатель
          </button>
        </div>
      </div>

      {/* ── СОЗДАТЕЛЬ ─────────────────────────────────────────────────── */}
      {role === 'creator' && (
        <div className="flex flex-col gap-3 animate-in fade-in duration-300 w-full max-w-125 mx-auto">
          {hasDraft && (
            <div className="w-full rounded-[22px] bg-[#0095FF]/10 border border-[#0095FF]/30 p-4 flex flex-col gap-3">
              <div>
                <p className="text-white font-semibold text-[15px]">У вас есть незаконченный розыгрыш</p>
                <p className="text-[12px] text-[#7D7D7D] mt-1 truncate">
                  {draft.title.trim() ? `«${draft.title.trim()}»` : 'Без названия'}
                </p>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => { haptic?.impactOccurred('medium'); router.push(draft.lastStep || '/create'); }}
                  className="flex-1 h-11 rounded-2xl bg-[#0095FF] text-white font-semibold text-[14px] active:scale-[0.97] transition-transform"
                >
                  Продолжить
                </button>
                <button
                  onClick={() => {
                    const tg = window.Telegram?.WebApp;
                    tg?.showPopup({
                      message: 'Удалить черновик и начать заново?',
                      buttons: [{ id: 'cancel', type: 'cancel' }, { id: 'reset', type: 'destructive', text: 'Удалить' }],
                    }, (id: string) => {
                      if (id !== 'reset') return;
                      haptic?.impactOccurred('heavy');
                      draft.reset();
                    });
                  }}
                  className="h-11 px-4 rounded-2xl bg-white/5 text-[#7D7D7D] text-[13px] active:scale-[0.97] transition-transform"
                >
                  Сбросить
                </button>
              </div>
            </div>
          )}
          <button
            onClick={() => { haptic?.impactOccurred('medium'); router.push('/create'); }}
            className="animated-border-btn w-full h-15.5 rounded-[30px] text-white font-semibold text-[17px] tracking-[-0.2px] active:scale-[0.97] transition-transform duration-150 cursor-pointer"
          >
            Создать розыгрыш
          </button>
          <div className="grid grid-cols-2 gap-3">
            <button
              onClick={() => { haptic?.impactOccurred('light'); router.push('/channels'); }}
              className="relative overflow-hidden text-left active:scale-[0.97] transition-transform duration-150 cursor-pointer bg-[#2E2F33] h-42.5 rounded-[30px]"
            >
              <img src="/channels.png" alt="Каналы" className="absolute top-1/2 -translate-y-1/2 right-0 h-30 w-auto object-contain pointer-events-none select-none" draggable={false} />
              <div className="absolute inset-0 flex flex-col justify-between px-5 pt-5 pb-3.75 z-10">
                <p className="text-white font-semibold text-[16px] leading-tight">Каналы</p>
                <p className="text-[10px] text-[#7D7D7D] leading-normal">Добавляйте каналы,&nbsp;в которых<br />проведете розыгрыш.</p>
              </div>
            </button>
            <button
              onClick={() => { haptic?.impactOccurred('light'); router.push('/templates'); }}
              className="relative overflow-hidden text-left active:scale-[0.97] transition-transform duration-150 cursor-pointer bg-[#2E2F33] h-42.5 rounded-[30px]"
            >
              <img src="/posts.png" alt="Посты" className="absolute top-1/2 -translate-y-1/2 right-0 h-30 w-auto object-contain pointer-events-none select-none" draggable={false} />
              <div className="absolute inset-0 flex flex-col justify-between px-5 pt-5 pb-3.75 z-10">
                <p className="text-white font-semibold text-[16px] leading-tight">Посты</p>
                <p className="text-[10px] text-[#7D7D7D] leading-normal">Добавляйте, редактируйте,<br />обновляйте посты для<br />розыгрышей.</p>
              </div>
            </button>
          </div>
          <button
            onClick={() => { haptic?.impactOccurred('medium'); router.push('/giveaways'); }}
            className="relative overflow-hidden text-left active:scale-[0.97] transition-transform duration-150 cursor-pointer w-full bg-[#2E2F33] h-42.75 rounded-[30px]"
          >
            <img src="/giveaways.png" alt="Розыгрыши" className="absolute top-1/2 -translate-y-1/2 right-0 h-35 w-auto object-contain pointer-events-none select-none" draggable={false} />
            <div className="absolute inset-0 flex flex-col justify-between px-5 pt-5 pb-3.75 z-10">
              <p className="text-white font-semibold text-[16px] leading-tight">Розыгрыши</p>
              <p className="text-[10px] text-[#7D7D7D] leading-normal">Управляйте созданными розыгрышами<br />из удобной админ-панели.</p>
            </div>
          </button>
        </div>
      )}

      {/* ── УЧАСТНИК ──────────────────────────────────────────────────── */}
      {role === 'participant' && (
        <div className="flex flex-col items-center justify-center mt-16 text-center animate-in fade-in duration-300">
          <span className="text-5xl mb-4 drop-shadow-md">🎁</span>
          <p className="text-[15px] font-medium text-white">Найдите розыгрыш</p>
          <p className="text-[13px] mt-1 text-[#7D7D7D]">Перейдите по ссылке от организатора, чтобы принять участие.</p>
        </div>
      )}

      {/* ── НОВОСТИ И ОБНОВЛЕНИЯ (если задан NEXT_PUBLIC_NEWS_URL) ── */}
      {NEWS_URL && (
        <div className="mt-auto pt-8 pb-4 text-center text-xs text-[#7D7D7D] animate-in fade-in duration-500">
          обновления и новости бота тут:{' '}
          <a href={NEWS_URL} onClick={handleNewsClick}
            className="text-[#0095FF] hover:underline font-semibold ml-0.5">
            {NEWS_URL.replace(/^https?:\/\//, '')}
          </a>
        </div>
      )}
    </main>
  );
}