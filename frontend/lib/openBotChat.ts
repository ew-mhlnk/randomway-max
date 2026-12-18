'use client';
import { botLink } from './config';
import { installTelegramShim } from './maxBridge';

export { BOT_USERNAME } from './config';

/**
 * Переход в чат с ботом, когда там нужно что-то прислать (пост) или прочитать инструкцию (канал).
 *
 * Сначала объясняем, что будет, потом открываем чат с ботом. Черновик розыгрыша сохранён
 * на устройстве, а бот после сохранения пришлёт кнопку, которая вернёт на тот же экран.
 * Параметр bot оставлен для совместимости вызовов — имя бота берётся из настроек.
 */
export function openBotChat(_bot: string, message: string, startParam?: string) {
  installTelegramShim();
  const tg = (window as any).Telegram?.WebApp;
  const url = botLink(startParam);
  if (!tg) { window.open(url, '_blank'); return; }

  const go = () => {
    tg.openTelegramLink(url);
    // Если MAX позволяет — закрываем приложение, чтобы чат с ботом не оказался под ним
    setTimeout(() => tg.close(), 350);
  };

  tg.showPopup({
    title: 'Переходим в бота',
    message,
    buttons: [
      { id: 'go', type: 'default', text: 'Открыть чат' },
      { id: 'cancel', type: 'cancel' },
    ],
  }, (id: string) => { if (id === 'go') go(); });
}
