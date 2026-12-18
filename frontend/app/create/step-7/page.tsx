'use client';
/* Шаг 7 «Бусты каналов» в MAX не нужен — бустов там нет. Если сюда попали
 * (например, из сохранённого черновика), сразу переходим к следующему шагу. */
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useGiveawayStore } from '@/store/useGiveawayStore';

export default function Step7Page() {
  const router = useRouter();
  const updateField = useGiveawayStore(s => s.updateField);
  useEffect(() => {
    updateField('useBoosts', false);
    updateField('boostChannels', []);
    router.replace('/create/step-8');
  }, [router, updateField]);
  return null;
}
