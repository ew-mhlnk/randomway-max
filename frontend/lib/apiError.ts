/**
 * Текст ошибки от сервера для показа человеку.
 *
 * Обычно сервер присылает { detail: "текст" }. Но при ошибке проверки полей (422)
 * detail — это список объектов, и раньше в окне появлялось «[object Object]».
 */
export function errorText(data: any, fallback = 'Что-то пошло не так. Попробуйте ещё раз.'): string {
  const d = data?.detail;
  if (typeof d === 'string' && d.trim()) return d;
  if (Array.isArray(d) && d.length) {
    const msg = d.map((x: any) => (typeof x === 'string' ? x : x?.msg)).filter(Boolean).join('\n');
    if (msg) return msg.replace(/^Value error, /, '');
  }
  return fallback;
}
