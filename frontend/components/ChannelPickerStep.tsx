'use client';
import { useEffect, useState } from 'react';
import { useTelegram } from '@/app/providers/TelegramProvider';
import PageHeader from './PageHeader';
import GradientButton from './GradientButton';
import { startAddChatFlow, PreparedIds } from '@/lib/addChatFlow';
import { useRefreshOnReturn } from '@/lib/useRefreshOnReturn';
export const API = 'https://api.randomway.pro/api/v1';
const BOT = (process.env.NEXT_PUBLIC_BOT_USERNAME || 'randomwaybot').toLowerCase().replace('_', '');
interface Channel {
  id: number; title: string; has_photo: boolean; photo_url?: string; members_formatted: string;
}
interface Props {
  title: string; subtitle: string; emptyHint: string; selected: number[];
  onToggle: (id: number) => void; onNext: () => void; nextLabel?: string; allowEmpty?: boolean;
}
export default function ChannelPickerStep({ title, subtitle, emptyHint, selected, onToggle, onNext, nextLabel = 'Далее >', allowEmpty }: Props) {
  const { initData, haptic } = useTelegram();
  const [channels, setChannels] = useState<Channel[]>([]);
  const [loading, setLoading] = useState(true);
  const [addingChannel, setAddingChannel] = useState(false);
  const [prepared, setPrepared] = useState<PreparedIds | null>(null);
  const loadChannels = () => {
    if (!initData) return;
    fetch(`${API}/channels`, { headers: { Authorization: `Bearer ${initData}` } })
      .then(r => r.json()).then(d => setChannels(d.channels || [])).finally(() => setLoading(false));
  };
  useEffect(() => { loadChannels(); }, [initData]);
  // Вернулись из бота / развернули приложение — подтягиваем свежий список
  useRefreshOnReturn(loadChannels, !!initData);
  // Предзагружаем prepared-кнопки сразу при монтировании (лечит блокировку жестов на iOS WebKit)
  useEffect(() => {
    if (!initData) return;
    fetch(`${API}/channels/prepared-request-chat`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${initData}` }
    })
    .then(r => r.json())
    .then(data => {
      if (data.status === 'success') setPrepared(data);
    })
    .catch(console.error);
  }, [initData]);
  const handleAddChannel = () => {
    startAddChatFlow({ api: API, bot: BOT, initData, prepared, haptic, setBusy: setAddingChannel, onAdded: loadChannels });
  };
  const handleNext = () => {
    if (!allowEmpty && selected.length === 0) { window.Telegram?.WebApp.showAlert(emptyHint); return; }
    haptic?.impactOccurred('medium'); onNext();
  };
  return (
    <div style={{ minHeight: '100vh', background: '#0B0B0B', display: 'flex', flexDirection: 'column' }}>
      <PageHeader title={title} />
      <main style={{ flex: 1, padding: '16px 16px 120px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <p style={{ fontSize: 13, color: '#7D7D7D', paddingLeft: 4, marginBottom: 4 }}>{subtitle}</p>
        {loading ? <p style={{ textAlign: 'center', marginTop: 40, color: '#7D7D7D', fontSize: 14 }}>Загрузка...</p> : (
          <>
            {channels.map(ch => {
              const active = selected.includes(ch.id);
              return (
                <button key={ch.id} onClick={() => { haptic?.selectionChanged(); onToggle(ch.id); }}
                  style={{ background: active ? 'rgba(0,149,255,0.10)' : '#2E2F33', borderRadius: 22, padding: '14px 16px', border: active ? '1.5px solid rgba(0,149,255,0.4)' : '1.5px solid transparent', display: 'flex', alignItems: 'center', gap: 12, cursor: 'pointer', textAlign: 'left', transition: 'all 0.15s' }}>
                  {ch.has_photo && ch.photo_url ? <img src={ch.photo_url} alt="" style={{ width: 44, height: 44, borderRadius: '50%', objectFit: 'cover', flexShrink: 0 }} /> : <div style={{ width: 44, height: 44, borderRadius: '50%', flexShrink: 0, background: 'linear-gradient(135deg, #0095FF, #5B3FF8)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 17, fontWeight: 600, color: '#fff' }}>{ch.title[0]}</div>}
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <p style={{ fontSize: 15, fontWeight: 600, color: '#fff', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{ch.title}</p>
                    <p style={{ fontSize: 11, color: '#7D7D7D', marginTop: 2 }}>{ch.members_formatted} подписчиков</p>
                  </div>
                  <div style={{ width: 24, height: 24, borderRadius: '50%', flexShrink: 0, border: active ? '2px solid #0095FF' : '2px solid rgba(255,255,255,0.22)', background: active ? '#0095FF' : 'transparent', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    {active && <svg width="12" height="12" viewBox="0 0 12 12" fill="none"><path d="M2 6l3 3 5-5" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>}
                  </div>
                </button>
              );
            })}
            <button onClick={handleAddChannel} disabled={addingChannel}
              style={{ padding: '16px', borderRadius: 22, cursor: addingChannel ? 'not-allowed' : 'pointer', border: '1.5px dashed rgba(255,255,255,0.15)', background: 'transparent', color: addingChannel ? '#424141' : '#0095FF', fontSize: 14, fontWeight: 500, textAlign: 'center', transition: 'all 0.15s', opacity: addingChannel ? 0.6 : 1 }}>
              {addingChannel ? 'Загрузка...' : '+ Добавить новый канал'}
            </button>
          </>
        )}
      </main>
      <div style={{ position: 'fixed', bottom: 0, left: 0, right: 0, padding: '12px 16px 28px', background: 'linear-gradient(to top, #0B0B0B 70%, transparent)' }}>
        <GradientButton onClick={handleNext}>{nextLabel}</GradientButton>
      </div>
    </div>
  );
}