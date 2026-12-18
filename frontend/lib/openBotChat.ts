'use client';

/**
 * Переход в чат с ботом, когда там нужно что-то прислать (пост, канал).
 *
 * Если мини-апп оставить открытым, на телефоне чат открывается ПОД ним и человек
 * не видит, что произошло. Поэтому сначала объясняем, что будет, потом открываем чат
 * и закрываем приложение. Черновик розыгрыша сохранён на устройстве, а бот после
 * сохранения пришлёт кнопку, которая вернёт на тот же экран.
 */
export function openBotChat(bot: string, message: string, startParam?: string) {
  const tg = window.Telegram?.WebApp as any;
  const url = `https://t.me/${bot}${startParam ? `?start=${startParam}` : ''}`;
  if (!tg) { window.open(url, '_blank'); return; }

  const go = () => {
    tg.openTelegramLink(url);
    // Небольшая пауза, чтобы Telegram успел открыть чат до закрытия приложения
    setTimeout(() => { try { tg.close(); } catch { /* старые клиенты */ } }, 350);
  };

  try {
    tg.showPopup({
      title: 'Переходим в бота',
      message,
      buttons: [
        { id: 'go', type: 'default', text: 'Открыть чат' },
        { id: 'cancel', type: 'cancel' },
      ],
    }, (id: string) => { if (id === 'go') go(); });
  } catch {
    go();
  }
}

export const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME || 'randomwaybot';
