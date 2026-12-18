/* frontend/lib/config.ts — все адреса и имена в одном месте (задаются при сборке). */

export const API = (process.env.NEXT_PUBLIC_API_URL || 'https://api-max.randomway.pro/api/v1').replace(/\/$/, '');

/** Имя бота в MAX — то, что идёт после max.ru/ в ссылке на бота. */
export const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME || 'randomway_bot';

/** Канал новостей (необязательно). Пусто — блок «Новости» на главной не показывается. */
export const NEWS_URL = process.env.NEXT_PUBLIC_NEWS_URL || '';

/** Ссылка на чат с ботом; start — параметр, который бот получит при открытии. */
export const botLink = (start?: string) =>
  `https://max.ru/${BOT_USERNAME}${start ? `?start=${encodeURIComponent(start)}` : ''}`;

/** Ссылка, открывающая мини-приложение с параметром запуска. */
export const appLink = (startParam?: string) =>
  `https://max.ru/${BOT_USERNAME}?startapp${startParam ? `=${encodeURIComponent(startParam)}` : ''}`;

/** «Поделиться» в MAX: открывает выбор чата с готовым текстом. */
export const shareLink = (text: string) => `https://max.ru/:share?text=${encodeURIComponent(text)}`;
