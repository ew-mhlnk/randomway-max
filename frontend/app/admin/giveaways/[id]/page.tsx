'use client';
import { useEffect, useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { ArrowLeft, Save, X } from 'lucide-react';

import { API } from '@/lib/config';

const MEDALS: Record<number, string> = { 1: '🥇', 2: '🥈', 3: '🥉' };
const placeLabel = (n: number) => `${MEDALS[n] ? MEDALS[n] + ' ' : ''}${n} место`;

export default function AdminGiveawayDetail() {
  const params = useParams();
  const giveawayId = params?.id;
  const router = useRouter();

  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  // Места, назначенные вручную: номер места → user_id. Пустые места выберет жребий.
  const [places, setPlaces] = useState<Record<number, number>>({});
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    const token = localStorage.getItem('admin_token');
    if (!token) { router.push('/admin/login'); return; }

    fetch(`${API}/admin/giveaways/${giveawayId}`, {
      headers: { 'Authorization': `Bearer ${token}` }
    })
      .then(res => res.json())
      .then(d => {
        setData(d);
        const initial: Record<number, number> = {};
        let next = 1;
        const taken = new Set<number>(d.participants.filter((p: any) => p.winner_place).map((p: any) => p.winner_place));
        d.participants.forEach((p: any) => {
          if (p.winner_place) initial[p.winner_place] = p.user_id;
          else if (p.is_winner) {           // старые победители без места — на ближайшее свободное
            while (taken.has(next)) next++;
            if (next <= d.info.winners_count) { initial[next] = p.user_id; taken.add(next); }
          }
        });
        setPlaces(initial);
        setLoading(false);
      });
  }, [giveawayId, router]);

  const total: number = data?.info?.winners_count || 0;
  const byUser = useMemo(() => {
    const m: Record<number, number> = {};
    Object.entries(places).forEach(([pl, uid]) => { m[uid] = Number(pl); });
    return m;
  }, [places]);
  const usersById = useMemo(() => {
    const m: Record<number, any> = {};
    (data?.participants || []).forEach((p: any) => { m[p.user_id] = p; });
    return m;
  }, [data]);

  /** Назначить участника на место (0 — снять). Занятое место освобождается у прежнего владельца. */
  const assign = (userId: number, place: number) => {
    setPlaces(prev => {
      const next: Record<number, number> = {};
      Object.entries(prev).forEach(([pl, uid]) => { if (uid !== userId) next[Number(pl)] = uid; });
      if (place > 0) next[place] = userId;
      return next;
    });
  };
  const clearPlace = (place: number) => setPlaces(prev => {
    const next = { ...prev }; delete next[place]; return next;
  });

  const assigned = Object.keys(places).length;
  const isCompleted = data?.info?.status === 'completed';

  const handleSave = async () => {
    if (isCompleted && assigned < total) {
      alert(`Розыгрыш уже завершён — заполните все ${total} мест.`);
      return;
    }
    const token = localStorage.getItem('admin_token');
    setIsSaving(true);
    try {
      const res = await fetch(`${API}/admin/giveaways/${giveawayId}/set-winners`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          assignments: Object.entries(places).map(([pl, uid]) => ({ user_id: uid, place: Number(pl) })),
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.ok) alert(body.message || 'Места сохранены');
      else alert(typeof body.detail === 'string' ? body.detail : 'Ошибка при сохранении');
    } finally {
      setIsSaving(false);
    }
  };

  if (loading) return <div className="min-h-screen bg-[#0a0a0a] flex items-center justify-center text-white">Загрузка...</div>;

  const userName = (p: any) => p ? (p.username ? `@${p.username}` : (p.first_name || `ID ${p.user_id}`)) : '—';

  return (
    <div className="min-h-screen bg-[#0a0a0a] text-white font-sans p-8">
      <div className="max-w-6xl mx-auto pb-24">

        {/* Шапка */}
        <header className="flex items-center gap-4 mb-8">
          <button onClick={() => router.push('/admin')} className="p-2 bg-white/5 hover:bg-white/10 rounded-lg transition-colors">
            <ArrowLeft size={20} />
          </button>
          <div>
            <h1 className="text-3xl font-bold">Розыгрыш #{data.info.id}</h1>
            <p className="text-gray-400">{data.info.title}</p>
          </div>
          <span className="ml-auto px-4 py-1.5 rounded-full text-sm font-bold uppercase tracking-wider bg-white/10">
            {data.info.status}
          </span>
        </header>

        {/* Настройки розыгрыша */}
        <div className="bg-[#121212] border border-white/10 p-6 rounded-xl shadow-sm mb-8 grid grid-cols-2 md:grid-cols-4 gap-4">
          <div><p className="text-gray-400 text-xs uppercase mb-1">Призов</p><p className="font-bold">{data.info.winners_count}</p></div>
          <div><p className="text-gray-400 text-xs uppercase mb-1">Капча</p><p className="font-bold">{data.info.use_captcha ? 'Да' : 'Нет'}</p></div>
          <div><p className="text-gray-400 text-xs uppercase mb-1">Бусты</p><p className="font-bold">{data.info.use_boosts ? 'Да' : 'Нет'}</p></div>
          <div><p className="text-gray-400 text-xs uppercase mb-1">Инвайты</p><p className="font-bold">{data.info.use_invites ? 'Да' : 'Нет'}</p></div>
        </div>

        {/* Распределение мест */}
        <div className="bg-[#121212] border border-white/10 rounded-xl shadow-sm mb-8">
          <div className="p-6 border-b border-white/10 flex flex-wrap justify-between items-center gap-2">
            <h2 className="text-lg font-bold">Распределение мест</h2>
            <p className="text-sm text-gray-400">
              Назначено вручную: <span className="text-white font-bold">{assigned} из {total}</span>
              {!isCompleted && total - assigned > 0 && <> • остальные {total - assigned} выберутся случайно</>}
            </p>
          </div>
          <div className="p-4 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {Array.from({ length: total }, (_, i) => i + 1).map(pl => {
              const uid = places[pl];
              const p = uid ? usersById[uid] : null;
              return (
                <div key={pl} className={`flex items-center gap-3 p-3 rounded-lg border ${uid ? 'border-blue-500/40 bg-blue-500/10' : 'border-white/10 bg-white/5'}`}>
                  <span className="font-bold w-24 shrink-0">{placeLabel(pl)}</span>
                  {uid ? (
                    <>
                      <span className="truncate flex-1">{userName(p)}</span>
                      <button onClick={() => clearPlace(pl)} title="Вернуть жребию"
                        className="p-1 rounded hover:bg-white/10 text-gray-400 hover:text-white"><X size={16} /></button>
                    </>
                  ) : (
                    <span className="text-gray-400 flex-1">🎲 {isCompleted ? 'не заполнено' : 'выберется случайно'}</span>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Таблица участников */}
        <div className="bg-[#121212] border border-white/10 rounded-xl overflow-hidden shadow-sm">
          <div className="p-6 border-b border-white/10">
            <h2 className="text-lg font-bold">Участники ({data.participants.length})</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-white/5 text-gray-400">
                <tr>
                  <th className="p-4 font-medium w-40">Место</th>
                  <th className="p-4 font-medium">Пользователь</th>
                  <th className="p-4 font-medium text-center">Друзья</th>
                  <th className="p-4 font-medium text-center">Буст</th>
                  <th className="p-4 font-medium text-center">Статус</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {data.participants.map((p: any) => {
                  const myPlace = byUser[p.user_id] || 0;
                  return (
                    <tr key={p.user_id} className={`transition-colors ${myPlace ? 'bg-blue-500/10' : 'hover:bg-white/5'}`}>
                      <td className="p-4">
                        <select
                          value={myPlace}
                          onChange={e => assign(p.user_id, Number(e.target.value))}
                          className="bg-[#1a1a1a] border border-white/15 rounded-lg px-2 py-1.5 text-sm w-full cursor-pointer"
                        >
                          <option value={0}>—</option>
                          {Array.from({ length: total }, (_, i) => i + 1).map(pl => (
                            <option key={pl} value={pl}>
                              {placeLabel(pl)}{places[pl] && places[pl] !== p.user_id ? ' (занято)' : ''}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="p-4">
                        <p className="font-bold text-white">{p.first_name}</p>
                        <p className="text-gray-400 text-xs">{p.username ? `@${p.username}` : `ID: ${p.user_id}`}</p>
                      </td>
                      <td className="p-4 text-center font-bold text-gray-300">{p.invite_count}</td>
                      <td className="p-4 text-center">{p.has_boosted ? '✅' : '—'}</td>
                      <td className="p-4 text-center">
                        {!p.is_active ? <span className="text-red-400 text-xs bg-red-500/10 px-2 py-1 rounded">Хитрец</span> : <span className="text-green-400 text-xs bg-green-500/10 px-2 py-1 rounded">Активен</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

      </div>

      {/* Плавающая панель сохранения */}
      <div className="fixed bottom-0 left-0 right-0 p-4 bg-[#0a0a0a]/90 backdrop-blur-md border-t border-white/10 flex justify-center">
        <button
          onClick={handleSave}
          disabled={isSaving}
          className="flex items-center gap-2 bg-blue-600 hover:bg-blue-500 text-white font-bold py-3 px-8 rounded-xl shadow-lg transition-transform active:scale-95 disabled:opacity-50"
        >
          <Save size={20} />
          {isSaving ? 'Сохранение...' : 'Сохранить места'}
        </button>
      </div>
    </div>
  );
}
