'use client';
import { openBotChat } from './openBotChat';
import { refreshSeveralTimes } from './useRefreshOnReturn';

export interface PreparedIds {
  prepared_id?: string | null;
  channel_id?: string | null;
  group_id?: string | null;
}

interface AddChatFlowOptions {
  api: string;
  bot: string;
  initData: string;
  prepared?: PreparedIds | null; // в MAX не используется (нет окна выбора канала)
  haptic?: any;
  setBusy: (busy: boolean) => void;
  onAdded: () => void; // перезагрузить список каналов
}

/**
 * Подключение канала в MAX. Окна «выбрать канал» здесь нет: человек добавляет бота
 * администратором в свой канал, бот сам это видит и записывает канал. Бот присылает
 * в личку пошаговую инструкцию, а приложение потом несколько раз обновляет список.
 */
export function startAddChatFlow({ api, bot, initData, haptic, setBusy, onAdded }: AddChatFlowOptions) {
  const tg = (window as any).Telegram?.WebApp;
  if (!tg) return;

  haptic?.impactOccurred('medium');
  setBusy(true);

  (async () => {
    try {
      await fetch(`${api}/bot/request-channel`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${initData}` },
      });
      openBotChat(
        bot,
        'Добавьте бота администратором в свой канал — он сам подключит канал и пришлёт подтверждение. '
        + 'Пошаговая инструкция уже в чате с ботом.',
        'newchannel',
      );
      refreshSeveralTimes(onAdded, [3000, 8000, 15000, 30000]);
    } catch {
      tg.showAlert('Ошибка связи с ботом.');
    } finally {
      setBusy(false);
    }
  })();
}
