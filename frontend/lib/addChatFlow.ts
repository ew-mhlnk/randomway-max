'use client';
import { openBotChat } from './openBotChat';
import { refreshSeveralTimes } from './useRefreshOnReturn';

export interface PreparedIds {
  prepared_id?: string | null; // legacy = канал
  channel_id?: string | null;
  group_id?: string | null;
}

interface AddChatFlowOptions {
  api: string;
  bot: string;
  initData: string;
  prepared: PreparedIds | null;
  haptic?: any;
  setBusy: (busy: boolean) => void;
  onAdded: () => void; // перезагрузить список каналов (вызывается несколько раз после выбора)
}

export function startAddChatFlow({
  api, bot, initData, prepared, haptic, setBusy, onAdded,
}: AddChatFlowOptions) {
  const tg = window.Telegram?.WebApp;
  if (!tg) return;

  haptic?.impactOccurred('medium');
  setBusy(true);

  const triggerBotFallback = async () => {
    try {
      await fetch(`${api}/bot/request-channel`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${initData}` },
      });
      openBotChat(
        bot,
        'Бот пришлёт кнопку «Добавить канал». Нажмите её и выберите канал — потом бот вернёт вас в приложение.',
        'newchannel',
      );
    } catch {
      tg.showAlert('Ошибка связи с ботом.');
    } finally {
      setBusy(false);
    }
  };

  const channelId = prepared?.channel_id || prepared?.prepared_id || null;
  const groupId   = prepared?.group_id || null;

  // requestChat появился в Bot API 9.6 (апрель 2026). На клиентах ниже
  // (в т.ч. текущий iOS) метод не работает — сразу уходим в бота, без зависания.
  if (!tg.isVersionAtLeast('9.6') || !channelId) {
    triggerBotFallback();
    return;
  }

  const runRequestChat = (preparedId: string) => {
    // Результат приходит в callback (Bot API 9.6): true — чат выбран, false — человек закрыл окно.
    // Раньше здесь был таймер на 2,5 с, который показывал «метод задерживается», пока человек
    // ещё выбирал канал. Таймер убран: окно выбора может быть открыто сколько угодно.
    let done = false;
    const finish = (ok: boolean) => {
      if (done) return;
      done = true;
      setBusy(false);
      if (ok) {
        haptic?.notificationOccurred('success');
        // Бот сохраняет канал в фоне (проверка прав, аватарка) — подгружаем список несколько раз
        refreshSeveralTimes(onAdded);
      }
    };

    try {
      (tg as any).requestChat(preparedId, (ok: boolean) => finish(!!ok));
    } catch {
      done = true;
      triggerBotFallback();
    }
  };

  // Нет группового prepared_id (старый бэкенд) — не спрашиваем, сразу канал.
  if (!groupId) {
    runRequestChat(channelId);
    return;
  }

  tg.showPopup({
    title: 'Что добавить?',
    message: 'Выберите тип чата для розыгрыша.',
    buttons: [
      { id: 'channel', type: 'default', text: '📁 Канал' },
      { id: 'group',   type: 'default', text: '💬 Группа' },
      { id: 'cancel',  type: 'cancel',  text: 'Отмена' },
    ],
  }, (buttonId: string) => {
    if (buttonId === 'channel') runRequestChat(channelId);
    else if (buttonId === 'group') runRequestChat(groupId);
    else setBusy(false);
  });
}