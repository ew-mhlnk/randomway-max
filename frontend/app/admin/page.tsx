'use client';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Users, Gift, Activity, LogOut } from 'lucide-react';

const API = 'https://api.randomway.pro/api/v1';

type TabKey = 'active' | 'completed' | 'cancelled';
const ACTIVE_STATUSES = ['active', 'pending', 'finalizing', 'pending_confirmation', 'draft'];

const fmtDate = (iso: string | null) => {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString('ru-RU', {
      day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow',
    });
  } catch { return '—'; }
};

export default function AdminDashboard() {
  const router = useRouter();
  const [stats, setStats] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<TabKey>('active');

  useEffect(() => {
    const token = localStorage.getItem('admin_token');
    if (!token) {
      router.push('/admin/login');
      return;
    }

    fetch(`${API}/admin/stats`, {
      headers: { 'Authorization': `Bearer ${token}` }
    })
      .then(res => {
        if (res.status === 401 || res.status === 403) throw new Error('Unauthorized');
        return res.json();
      })
      .then(data => {
        setStats(data);
        setLoading(false);
      })
      .catch(() => {
        localStorage.removeItem('admin_token');
        router.push('/admin/login');
      });
  }, [router]);

  if (loading) return <div className="min-h-screen bg-[#0a0a0a] flex items-center justify-center text-white">Загрузка...</div>;

  const matchTab = (status: string, tab: TabKey) =>
    tab === 'active' ? ACTIVE_STATUSES.includes(status)
    : tab === 'completed' ? status === 'completed'
    : status === 'cancelled';

  const counts = {
    active:    stats.giveaways.filter((g: any) => matchTab(g.status, 'active')).length,
    completed: stats.giveaways.filter((g: any) => matchTab(g.status, 'completed')).length,
    cancelled: stats.giveaways.filter((g: any) => matchTab(g.status, 'cancelled')).length,
  };
  const filtered = stats.giveaways.filter((g: any) => matchTab(g.status, activeTab));
  const tabs: [TabKey, string][] = [['active', 'Активные'], ['completed', 'Завершённые'], ['cancelled', 'Отменённые']];

  return (
    <div className="min-h-screen bg-[#0a0a0a] text-white font-sans p-8">
      <div className="max-w-6xl mx-auto">
        
        <header className="flex items-center justify-between mb-8 pb-4 border-b border-white/10">
          <h1 className="text-3xl font-bold">Командный центр</h1>
          <button 
            onClick={() => { localStorage.removeItem('admin_token'); router.push('/admin/login'); }}
            className="flex items-center gap-2 px-4 py-2 bg-white/5 hover:bg-white/10 border border-white/10 rounded-lg transition-colors text-sm"
          >
            <LogOut size={16} /> Выйти
          </button>
        </header>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
          <div className="bg-[#121212] border border-white/10 p-6 rounded-xl shadow-sm">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-gray-400 text-sm font-medium">Всего пользователей</h3>
              <Users size={20} className="text-gray-500" />
            </div>
            <span className="text-4xl font-bold">{stats.total_users}</span>
          </div>

          <div className="bg-[#121212] border border-white/10 p-6 rounded-xl shadow-sm">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-gray-400 text-sm font-medium">Всего розыгрышей</h3>
              <Gift size={20} className="text-gray-500" />
            </div>
            <span className="text-4xl font-bold">{stats.total_giveaways}</span>
          </div>

          <div className="bg-[#121212] border border-white/10 p-6 rounded-xl shadow-sm">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-gray-400 text-sm font-medium">Активных розыгрышей</h3>
              <Activity size={20} className="text-blue-500" />
            </div>
            <span className="text-4xl font-bold text-blue-500">{stats.active_giveaways}</span>
          </div>
        </div>

        {/* 🚀 ТАБЛИЦА С ВЫВОДОМ НАЗВАНИЯ И ЮЗЕРНЕЙМА КАНАЛА */}
        <div className="bg-[#121212] border border-white/10 rounded-xl overflow-hidden shadow-sm">
          <div className="p-6 border-b border-white/10 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <h2 className="text-lg font-bold">Все розыгрыши платформы</h2>
            <div className="flex gap-2">
              {tabs.map(([key, label]) => (
                <button key={key} onClick={() => setActiveTab(key)}
                  className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                    activeTab === key ? 'bg-blue-600 text-white' : 'bg-white/5 text-gray-400 hover:bg-white/10'
                  }`}>
                  {label} <span className="opacity-60">({counts[key]})</span>
                </button>
              ))}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-white/5 text-gray-400">
                <tr>
                  <th className="p-4 font-medium w-16">ID</th>
                  <th className="p-4 font-medium">Название</th>
                  <th className="p-4 font-medium">Канал публикации</th>
                  <th className="p-4 font-medium">Кол-во Призов</th>
                  <th className="p-4 font-medium">Завершение (МСК)</th>
                  <th className="p-4 font-medium">Статус</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {filtered.map((gw: any) => (
                  <tr 
                    key={gw.id} 
                    onClick={() => router.push(`/admin/giveaways/${gw.id}`)}
                    className="hover:bg-white/10 transition-colors cursor-pointer"
                  >
                    <td className="p-4 text-gray-400">#{gw.id}</td>
                    <td className="p-4 font-medium">{gw.title}</td>
                    
                    {/* 🚀 ВЫВОД КАНАЛА И ССЫЛКИ НА ЮЗЕРНЕЙМ */}
                    <td className="p-4">
                      {gw.publish_channels && gw.publish_channels.length > 0 ? (
                        <div className="flex flex-col gap-1 max-w-[200px]">
                          {gw.publish_channels.map((ch: any, idx: number) => (
                            <div key={idx} className="truncate">
                              <span className="font-semibold text-white block text-sm">{ch.title}</span>
                              {ch.username ? (
                                <a 
                                  href={`https://t.me/${ch.username}`} 
                                  target="_blank" 
                                  rel="noopener noreferrer"
                                  className="text-blue-400 hover:text-blue-300 hover:underline text-xs block mt-0.5"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  @{ch.username}
                                </a>
                              ) : (
                                <span className="text-gray-500 text-xs block mt-0.5">приватный</span>
                              )}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <span className="text-gray-600">—</span>
                      )}
                    </td>

                    <td className="p-4">{gw.winners} 🏆</td>
                    <td className="p-4 text-gray-300 whitespace-nowrap">{fmtDate(gw.end_date)}</td>
                    <td className="p-4">
                      <span className={`px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider ${
                        gw.status === 'active' ? 'bg-green-500/20 text-green-400' : 
                        gw.status === 'completed' ? 'bg-gray-500/20 text-gray-400' : 'bg-yellow-500/20 text-yellow-400'
                      }`}>
                        {gw.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

      </div>
    </div>
  );
}