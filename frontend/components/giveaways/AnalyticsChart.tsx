'use client';
import { useState } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, XAxis, YAxis,
  Tooltip, ResponsiveContainer
} from 'recharts';

interface AnalyticsChartProps {
  data: Array<{ date: string; participants: number; joins: number; leaves: number }>;
}

const BLUE = '#0095FF';
const PINK = '#FF09D2';

export function AnalyticsChart({ data }: AnalyticsChartProps) {
  const [chartType, setChartType] = useState<'area' | 'bars'>('area'); // дефолт — кривая

  if (!data || data.length === 0) {
    return (
      <div className="bg-[#2E2F33] border border-white/5 rounded-xl p-6 mb-6 flex flex-col items-center justify-center text-center h-48">
        <p className="text-gray-400 text-sm">Недостаточно данных для графика</p>
      </div>
    );
  }

  const formattedData = data.map(item => {
    const d = new Date(item.date);
    return { ...item, displayDate: `${d.getDate()} ${d.toLocaleString('ru', { month: 'short' })}` };
  });

  const tooltipProps = {
    cursor: { fill: 'rgba(255,255,255,0.04)', stroke: 'rgba(255,255,255,0.1)' },
    contentStyle: { backgroundColor: '#111113', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '12px' },
    itemStyle: { fontSize: 12 },
    labelStyle: { color: '#7D7D7D', marginBottom: 4, fontSize: 12 },
  };

  const barMinWidth = Math.max(formattedData.length * 56, 320); // столбикам даём горизонтальный скролл

  return (
    <div className="bg-[#2E2F33] border border-white/5 rounded-xl p-5 mb-6">
      {/* Заголовок + переключатель вида */}
      <div className="flex items-center justify-between mb-4 gap-3">
        <h3 className="text-sm font-semibold text-white">Динамика аудитории</h3>
        <div className="flex bg-[#161616] p-1 rounded-lg shrink-0">
          <button
            onClick={() => setChartType('area')}
            className={`px-3 py-1 rounded-md text-[11px] font-medium transition-all ${
              chartType === 'area' ? 'bg-[#2E2F33] text-white shadow-sm' : 'text-gray-500'
            }`}
          >
            Кривая
          </button>
          <button
            onClick={() => setChartType('bars')}
            className={`px-3 py-1 rounded-md text-[11px] font-medium transition-all ${
              chartType === 'bars' ? 'bg-[#2E2F33] text-white shadow-sm' : 'text-gray-500'
            }`}
          >
            Столбики
          </button>
        </div>
      </div>

      {chartType === 'area' ? (
        <div className="h-48 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={formattedData} margin={{ top: 10, right: 4, left: -20, bottom: 0 }}>
              <defs>
                <linearGradient id="gradJoins" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={BLUE} stopOpacity={0.35}/>
                  <stop offset="95%" stopColor={BLUE} stopOpacity={0}/>
                </linearGradient>
                <linearGradient id="gradParts" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={PINK} stopOpacity={0.3}/>
                  <stop offset="95%" stopColor={PINK} stopOpacity={0}/>
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
              <XAxis dataKey="displayDate" stroke="#7D7D7D" fontSize={10} tickLine={false} axisLine={false} />
              <YAxis stroke="#7D7D7D" fontSize={10} tickLine={false} axisLine={false} allowDecimals={false} width={28} />
              <Tooltip {...tooltipProps} />
              <Area type="monotone" name="Приток в каналы" dataKey="joins"
                stroke={BLUE} strokeWidth={2} fill="url(#gradJoins)" />
              <Area type="monotone" name="Новые участники" dataKey="participants"
                stroke={PINK} strokeWidth={2} fill="url(#gradParts)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <div style={{ width: barMinWidth, height: 192 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={formattedData} margin={{ top: 10, right: 8, left: -20, bottom: 0 }} barGap={4}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                <XAxis dataKey="displayDate" stroke="#7D7D7D" fontSize={10} tickLine={false} axisLine={false} interval={0} />
                <YAxis stroke="#7D7D7D" fontSize={10} tickLine={false} axisLine={false} allowDecimals={false} width={28} />
                <Tooltip {...tooltipProps} />
                <Bar name="Приток в каналы" dataKey="joins" fill={BLUE} radius={[5, 5, 0, 0]} maxBarSize={18} />
                <Bar name="Новые участники" dataKey="participants" fill={PINK} radius={[5, 5, 0, 0]} maxBarSize={18} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Легенда */}
      <div className="flex gap-4 mt-3 justify-center">
        <span className="flex items-center gap-1.5 text-[11px] text-gray-400">
          <span className="w-2.5 h-2.5 rounded-sm" style={{ background: BLUE }}></span>Приток в каналы
        </span>
        <span className="flex items-center gap-1.5 text-[11px] text-gray-400">
          <span className="w-2.5 h-2.5 rounded-sm" style={{ background: PINK }}></span>Новые участники
        </span>
      </div>
    </div>
  );
}