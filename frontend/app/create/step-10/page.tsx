'use client';
/* Шаг 10 «Защита от ботов» (капча) в MAX-версии убран. Если сюда попали
 * (например, из сохранённого черновика), сразу переходим к публикации. */
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useGiveawayStore } from '@/store/useGiveawayStore';

export default function Step10Page() {
  const router = useRouter();
  const updateField = useGiveawayStore(s => s.updateField);
  useEffect(() => {
    updateField('useCaptcha', false);
    router.replace('/create/step-11');
  }, [router, updateField]);
  return null;
}
