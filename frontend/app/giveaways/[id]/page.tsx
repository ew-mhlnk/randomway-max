'use client';
import { errorText } from '@/lib/apiError';
import { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useTelegram } from '@/app/providers/TelegramProvider';
import PageHeader from '@/components/PageHeader';
import BottomSheet from '@/components/BottomSheet';
import { AnalyticsCards } from '@/components/giveaways/AnalyticsCards';
import { AnalyticsChart } from '@/components/giveaways/AnalyticsChart';

const API = 'https://api.randomway.pro/api/v1';

export default function CreatorGiveawayPage() {
  const params = useParams();
  const router = useRouter();
  const giveawayId = params?.id;
  const { initData, haptic } = useTelegram();
  const [isLoading, setIsLoading] = useState(true);
  const [status, setStatus] = useState<string>('loading');
  const [winners, setWinners] = useState<any[]>([]);
  const [endDate, setEndDate] = useState<string | null>(null);
  const [rescheduleOpen, setRescheduleOpen] = useState(false);
  const [newEnd, setNewEnd] = useState('');
  const [rescheduling, setRescheduling] = useState(false);
  const [analytics, setAnalytics] = useState<any>(null);

  // Состояния для довыбора победителей
  const [drawOpen, setDrawOpen] = useState(false);
  const [drawCount, setDrawCount] = useState(1);
  const [drawing, setDrawing] = useState(false);

  // 🚀 Сохранение стоимости и валюты в локальную память устройства (безопасно для БД)
  const [cost, setCost] = useState<string>('');
  const [currency, setCurrency] = useState<'RUB' | 'USD' | 'EUR'>('RUB');

  useEffect(() => {
    if (typeof window !== 'undefined' && giveawayId) {
      const savedCost = localStorage.getItem(`gw_cost_${giveawayId}`);
      const savedCurrency = localStorage.getItem(`gw_currency_${giveawayId}`);
      if (savedCost) setCost(savedCost);
      if (savedCurrency) setCurrency(savedCurrency as any);
    }
  }, [giveawayId]);

  const handleCostChange = (val: string) => {
    setCost(val);
    if (typeof window !== 'undefined' && giveawayId) {
      localStorage.setItem(`gw_cost_${giveawayId}`, val);
    }
  };

  const handleCurrencyChange = (val: 'RUB' | 'USD' | 'EUR') => {
    setCurrency(val);
    if (typeof window !== 'undefined' && giveawayId) {
      localStorage.setItem(`gw_currency_${giveawayId}`, val);
    }
  };

  const fetchData = async () => {
    if (!initData || !giveawayId) return;
    try {
      const [statRes, anRes] = await Promise.all([
        fetch(`${API}/giveaways/${giveawayId}/status`, { headers: { Authorization: `Bearer ${initData}` } }),
        fetch(`${API}/giveaways/${giveawayId}/analytics`, { headers: { Authorization: `Bearer ${initData}` } })
      ]);
      if (!statRes.ok || !anRes.ok) throw new Error("Ошибка загрузки данных");
      const statData = await statRes.json();
      const anData = await anRes.json();
      setStatus(statData.status);
      setEndDate(statData.end_date || null);
      if (statData.status === 'completed') setWinners(statData.winners || []);
      setAnalytics(anData);
    } catch (e) { 
      console.error(e); 
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
    let interval: NodeJS.Timeout;
    if (status === 'finalizing') interval = setInterval(fetchData, 3000);
    return () => clearInterval(interval);
  }, [initData, giveawayId, status]);

  // datetime-local работает в местном времени без часового пояса: переводим туда и обратно
  const toLocalInput = (iso: string) => {
    const d = new Date(iso);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  const openReschedule = () => {
    haptic?.impactOccurred('light');
    const base = endDate ? new Date(endDate) : new Date(Date.now() + 86400000);
    setNewEnd(toLocalInput(base.toISOString()));
    setRescheduleOpen(true);
  };

  const handleReschedule = async () => {
    const tg = window.Telegram?.WebApp;
    if (!newEnd) { tg?.showAlert('Выберите дату и время'); return; }
    const when = new Date(newEnd);
    if (isNaN(when.getTime()) || when.getTime() <= Date.now()) {
      tg?.showAlert('Новая дата итогов должна быть в будущем'); return;
    }
    setRescheduling(true);
    try {
      const res = await fetch(`${API}/giveaways/${giveawayId}/end-date`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${initData}` },
        body: JSON.stringify({ end_date: when.toISOString() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(errorText(data, 'Не удалось перенести'));
      haptic?.notificationOccurred('success');
      setEndDate(data.end_date);
      setRescheduleOpen(false);
      tg?.showAlert(`Итоги перенесены на ${when.toLocaleString('ru', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })}`);
    } catch (e: any) {
      haptic?.notificationOccurred('error');
      tg?.showAlert(e.message);
    } finally {
      setRescheduling(false);
    }
  };

  const [confirming, setConfirming] = useState(false);
  const handleConfirm = async () => {
    const tg = window.Telegram?.WebApp;
    setConfirming(true);
    try {
      const res = await fetch(`${API}/giveaways/${giveawayId}/confirm`, {
        method: 'POST', headers: { Authorization: `Bearer ${initData}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(errorText(data, 'Не удалось опубликовать'));
      haptic?.notificationOccurred('success');
      tg?.showAlert('Розыгрыш запущен! Пост публикуется в выбранных каналах.');
      fetchData();
    } catch (e: any) {
      haptic?.notificationOccurred('error');
      tg?.showAlert(e.message);
    } finally {
      setConfirming(false);
    }
  };

  const handleExportCSV = async () => {
    haptic?.impactOccurred('medium');
    try {
      const res = await fetch(`${API}/giveaways/${giveawayId}/export`, {
        headers: { 'Authorization': `Bearer ${initData}` }
      });
      if (!res.ok) throw new Error();
      window.Telegram?.WebApp?.showAlert("Файл со списком отправлен вам в бот! 📄");
      haptic?.notificationOccurred('success');
    } catch (e) {
      window.Telegram?.WebApp?.showAlert("Ошибка при формировании файла.");
    }
  };

  const handleFinalize = async () => {
    const tg = window.Telegram?.WebApp;
    tg?.showPopup({
      message: 'Подвести итоги досрочно?',
      buttons:[{ id: 'cancel', type: 'cancel', text: 'Отмена' }, { id: 'ok', type: 'destructive', text: 'Запустить' }]
    }, async (btn: string) => {
      if (btn !== 'ok') return;
      haptic?.impactOccurred('heavy');
      setStatus('finalizing');
      await fetch(`${API}/giveaways/${giveawayId}/finalize`, { method: 'POST', headers: { Authorization: `Bearer ${initData}` } });
    });
  };

  const handleCancel = async () => {
    const tg = window.Telegram?.WebApp;
    tg?.showPopup({
      message: 'Вы уверены, что хотите отменить розыгрыш? Вернуть его будет невозможно.',
      buttons:[{ id: 'no', type: 'cancel', text: 'Оставить' }, { id: 'yes', type: 'destructive', text: 'Да, отменить' }]
    }, async (btn: string) => {
      if (btn !== 'yes') return;
      haptic?.impactOccurred('heavy');
      setIsLoading(true);
      try {
        const res = await fetch(`${API}/giveaways/${giveawayId}/cancel`, { 
          method: 'POST', 
          headers: { Authorization: `Bearer ${initData}` } 
        });
        if (res.ok) {
          setStatus('cancelled');
          tg?.showAlert('Розыгрыш отменен.');
        } else {
          const err = await res.json();
          tg?.showAlert(errorText(err, 'Ошибка при отмене'));
        }
      } catch (e) {
        tg?.showAlert('Ошибка сети');
      } finally {
        setIsLoading(false);
      }
    });
  };

  const handleDelete = async () => {
    const tg = window.Telegram?.WebApp;
    tg?.showPopup({
      title: 'Удалить розыгрыш?',
      message: 'Розыгрыш будет удалён из вашего списка вместе со статистикой. Совет: перед удалением выгрузите участников в Excel.',
      buttons: [
        { id: 'no', type: 'cancel', text: 'Отмена' },
        { id: 'yes', type: 'destructive', text: 'Удалить' }
      ]
    }, async (btn: string) => {
      if (btn !== 'yes') return;
      haptic?.impactOccurred('heavy');
      try {
        const res = await fetch(`${API}/giveaways/${giveawayId}`, {
          method: 'DELETE', headers: { Authorization: `Bearer ${initData}` }
        });
        if (res.ok) { tg?.showAlert('Розыгрыш удалён.'); router.push('/giveaways'); }
        else { const e = await res.json(); tg?.showAlert(errorText(e, 'Ошибка удаления')); }
      } catch { tg?.showAlert('Ошибка сети'); }
    });
  };

  const handleDrawAdditional = async () => {
    const tg = window.Telegram?.WebApp;
    setDrawing(true);
    try {
      const res = await fetch(`${API}/giveaways/${giveawayId}/draw-additional`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${initData}` },
        body: JSON.stringify({ count: drawCount }),
      });
      const data = await res.json();
      if (res.ok) {
        haptic?.notificationOccurred('success');
        tg?.showAlert(data.drawn_count > 0
          ? `Довыбрано победителей: ${data.drawn_count}. Пост с ними опубликован в каналах итогов.`
          : 'Подходящих участников не осталось: все уже победили или не выполнили условия.');
        setDrawOpen(false);
        fetchData(); // обновим список победителей
      } else {
        tg?.showAlert(errorText(data));
      }
    } catch {
      tg?.showAlert('Ошибка сети');
    } finally {
      setDrawing(false);
    }
  };

  // 🚀 Вычисление общего притока за весь период розыгрыша
  const totalJoins = analytics?.chart_data?.reduce((sum: number, day: any) => sum + (day.joins || 0), 0) || 0;
  
  // 🚀 Вычисление цены подписчика
  const costNum = parseFloat(cost) || 0;
  const costPerSub = totalJoins > 0 ? (costNum / totalJoins).toFixed(2) : '0.00';

  return (
    <div className="min-h-screen bg-[#0B0B0B] flex flex-col">
      <PageHeader title="Статистика розыгрыша" />
      <main className="flex-1 p-4 pb-24 animate-in fade-in duration-300">
        {/* Дата итогов — наверху, чтобы перенос было легко найти */}
        {['active', 'pending', 'pending_confirmation'].includes(status) && !isLoading && (
          <div className="mb-4 bg-[#2E2F33] p-4 rounded-2xl border border-[#0095FF]/20">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-[11px] text-[#7D7D7D]">🏁 Подведение итогов</p>
                <p className="text-white font-semibold text-[16px] mt-0.5">
                  {endDate
                    ? new Date(endDate).toLocaleString('ru', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })
                    : 'не задано'}
                </p>
              </div>
              <button onClick={openReschedule}
                className="shrink-0 h-10 px-4 rounded-xl bg-[#0095FF] text-white text-[13px] font-semibold active:scale-95 transition-transform">
                Изменить дату
              </button>
            </div>
            {status === 'active' && (
              <p className="text-[11px] text-[#7D7D7D] mt-2 leading-relaxed">
                Можно перенести на любой день и время — раньше или позже. Подвести итоги прямо сейчас — кнопкой внизу страницы.
              </p>
            )}
          </div>
        )}

        {isLoading ? (
          <div className="flex flex-col items-center justify-center mt-20">
            <div className="w-8 h-8 border-2 border-[#0095FF] border-t-transparent rounded-full animate-spin"></div>
            <p className="text-gray-400 mt-4 text-sm">Загрузка аналитики...</p>
          </div>
        ) : !analytics ? (
          <div className="flex flex-col items-center justify-center mt-20 text-center">
            <span className="text-5xl mb-4">⚠️</span>
            <p className="text-gray-400 text-sm">Не удалось загрузить статистику.<br/>Попробуйте перезайти в приложение.</p>
          </div>
        ) : (
          <>
            <AnalyticsCards analytics={analytics} />

            {/* 🚀 Блок эффективности закупа (Экономика рекламы) */}
            <div className="bg-[#2E2F33] p-5 rounded-2xl border border-white/5 mb-6">
              <h3 className="text-sm font-semibold text-white mb-3 flex items-center gap-1.5">
                <span>Эффективность рекламы</span> 💰
              </h3>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="text-[11px] text-[#7D7D7D] block mb-1.5">Стоимость розыгрыша</label>
                  <div className="flex gap-1.5">
                    <input
                      type="number"
                      placeholder="0"
                      value={cost}
                      onChange={(e) => handleCostChange(e.target.value)}
                      className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-1.5 text-white text-sm outline-none focus:border-[#0095FF] transition-colors"
                      style={{ fontSize: '14px' }}
                    />
                    <select
                      value={currency}
                      onChange={(e) => handleCurrencyChange(e.target.value as any)}
                      className="bg-white/5 border border-white/10 rounded-xl px-1 py-1.5 text-white text-xs outline-none focus:border-[#0095FF] transition-colors cursor-pointer"
                    >
                      <option value="RUB">RUB</option>
                      <option value="USD">USD</option>
                      <option value="EUR">EUR</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="text-[11px] text-[#7D7D7D] block mb-1.5">Цена подписчика (CPF)</label>
                  <div className="h-9 flex items-center">
                    <p className="text-lg font-bold text-white">
                      {costPerSub} <span className="text-xs text-[#7D7D7D] font-normal">{currency} / подп.</span>
                    </p>
                  </div>
                </div>
              </div>
              <div className="mt-3.5 pt-3 border-t border-white/5 flex justify-between text-[11px]">
                <span className="text-[#7D7D7D]">Всего новых подписчиков (общий приток):</span>
                <span className="text-white font-semibold">{totalJoins} подп.</span>
              </div>
            </div>

            <AnalyticsChart data={analytics.chart_data} />
            <button
              onClick={handleExportCSV}
              className="w-full mb-6 flex items-center justify-center gap-2 py-3.5 rounded-xl bg-white/5 border border-white/10 text-white font-medium active:scale-95 transition-transform"
            >
              <span className="text-lg">📊</span> Экспорт в Excel (в бота)
            </button>
          </>
        )}

        {status === 'cancelled' && !isLoading && (
          <div className="mb-6 p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-center text-sm font-medium">
            Этот розыгрыш был отменен.
          </div>
        )}

        {status === 'pending_confirmation' && !isLoading && (
          <div className="mt-4 p-4 rounded-2xl bg-orange-500/10 border border-orange-500/20">
            <p className="text-orange-300 text-sm font-medium">Розыгрыш ещё не опубликован</p>
            <p className="text-[12px] text-[#9A9A9A] mt-1 leading-relaxed">
              Проверьте превью поста в боте и опубликуйте. Если дата итогов уже прошла — сначала перенесите её.
            </p>
            <button onClick={handleConfirm} disabled={confirming}
              className="w-full mt-3 h-12 rounded-xl bg-[#0095FF] text-white font-bold text-[15px] disabled:opacity-50 active:scale-95 transition-transform">
              {confirming ? 'Публикуем...' : 'Опубликовать'}
            </button>
          </div>
        )}

        {['active', 'pending', 'pending_confirmation'].includes(status) && !isLoading && (
          <div className="flex flex-col gap-3 mt-4">
            {status === 'active' && (
              <button onClick={handleFinalize} className="w-full h-14 rounded-2xl font-bold text-[16px] bg-white/10 text-white border border-white/20 active:scale-95 transition-transform">
                Подвести итоги досрочно
              </button>
            )}
            <button onClick={handleCancel} className="w-full h-14 rounded-2xl font-bold text-[16px] bg-red-500/10 text-red-500 border border-red-500/20 active:scale-95 transition-transform">
              Отменить розыгрыш
            </button>
          </div>
        )}

        {status === 'finalizing' && (
          <div className="flex flex-col items-center text-center mt-10">
            <div className="w-12 h-12 border-4 border-[#0095FF] border-t-transparent rounded-full animate-spin"></div>
            <p className="text-gray-400 mt-4">Бот проверяет подписки и крутит рулетку...</p>
          </div>
        )}

        {status === 'completed' && !isLoading && (
          <>
            <div className="mt-4 bg-[#2E2F33] p-5 rounded-2xl border border-white/5">
              <div className="flex justify-between items-end mb-4">
                <h3 className="font-bold text-white text-lg">🏆 Победители</h3>
              </div>
              <div className="flex flex-col gap-3">
                {winners.map((w, i) => (
                  <div key={i} className="bg-white/5 p-3 rounded-xl flex items-center gap-3">
                    <div className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center text-sm font-bold text-white">{i + 1}</div>
                    <div>
                      <p className="font-medium text-white text-sm">{w.name}</p>
                      {w.username && <p className="text-xs text-gray-400">@{w.username}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Панель довыбора победителей */}
            <div className="mt-4">
              {!drawOpen ? (
                <button onClick={() => { haptic?.impactOccurred('medium'); setDrawOpen(true); }}
                  className="w-full h-14 rounded-2xl font-bold text-[16px] bg-white/10 text-white border border-white/20 active:scale-95 transition-transform">
                  Довыбрать победителей
                </button>
              ) : (
                <div className="bg-[#2E2F33] p-5 rounded-2xl border border-white/5 flex flex-col gap-4">
                  <p className="text-sm text-white font-medium">Сколько ещё победителей выбрать?</p>
                  <div className="flex items-center justify-center gap-6">
                    <button onClick={() => { haptic?.selectionChanged(); setDrawCount(Math.max(1, drawCount - 1)); }}
                      className="w-12 h-12 rounded-full bg-white/5 border border-white/10 text-white text-2xl">−</button>
                    <span className="text-4xl font-bold text-white w-16 text-center">{drawCount}</span>
                    <button onClick={() => { haptic?.selectionChanged(); setDrawCount(Math.min(100, drawCount + 1)); }}
                      className="w-12 h-12 rounded-full bg-[#0095FF] text-white text-2xl">+</button>
                  </div>
                  <p className="text-[11px] text-[#7D7D7D] text-center">
                    Выберутся случайно из активных участников, которые ещё не победили (с учётом бустов и инвайтов). Новый пост уйдёт в каналы итогов.
                  </p>
                  <div className="flex gap-3">
                    <button onClick={() => setDrawOpen(false)}
                      className="flex-1 h-12 rounded-xl bg-white/5 text-gray-300 text-sm font-medium">Отмена</button>
                    <button onClick={handleDrawAdditional} disabled={drawing}
                      className="flex-1 h-12 rounded-xl bg-[#0095FF] text-white text-sm font-bold disabled:opacity-50">
                      {drawing ? 'Выбираем...' : `Довыбрать ${drawCount}`}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </>
        )}

        {['completed', 'cancelled'].includes(status) && !isLoading && (
          <button onClick={handleDelete}
            className="w-full mt-4 h-14 rounded-2xl font-bold text-[16px] bg-red-500/10 text-red-500 border border-red-500/20 active:scale-95 transition-transform">
            Удалить розыгрыш
          </button>
        )}
      </main>
      <BottomSheet isOpen={rescheduleOpen} onClose={() => setRescheduleOpen(false)} title="Перенести итоги" maxHeight="60vh">
        <p style={{ fontSize: 13, color: '#7D7D7D', marginBottom: 12, lineHeight: 1.5 }}>
          Выберите любые дату и время — раньше или позже текущей. Участники и их шансы сохранятся.
        </p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
          {[
            { label: '+1 час', ms: 3600e3 }, { label: '+1 день', ms: 86400e3 },
            { label: '+3 дня', ms: 3 * 86400e3 }, { label: '+1 неделя', ms: 7 * 86400e3 },
          ].map(opt => (
            <button key={opt.label}
              onClick={() => {
                haptic?.selectionChanged();
                // От текущей даты итогов (если она ещё впереди), иначе — от «сейчас»
                const cur = endDate ? new Date(endDate).getTime() : 0;
                const base = Math.max(cur, Date.now());
                setNewEnd(toLocalInput(new Date(base + opt.ms).toISOString()));
              }}
              style={{ padding: '8px 14px', borderRadius: 12, background: 'rgba(0,149,255,0.12)',
                border: '1px solid rgba(0,149,255,0.35)', color: '#4DB5FF', fontSize: 13, cursor: 'pointer' }}>
              {opt.label}
            </button>
          ))}
        </div>
        <input type="datetime-local" value={newEnd} onChange={e => setNewEnd(e.target.value)}
          style={{ width: '100%', padding: '14px 16px', borderRadius: 14, background: '#1C1C1E',
            border: '1px solid rgba(255,255,255,0.12)', color: '#fff', fontSize: 16, colorScheme: 'dark' }} />
        <button onClick={handleReschedule} disabled={rescheduling}
          style={{ width: '100%', marginTop: 14, height: 50, borderRadius: 16, background: '#0095FF',
            color: '#fff', fontSize: 15, fontWeight: 600, border: 'none', opacity: rescheduling ? 0.6 : 1 }}>
          {rescheduling ? 'Сохраняем...' : 'Сохранить'}
        </button>
      </BottomSheet>

    </div>
  );
}