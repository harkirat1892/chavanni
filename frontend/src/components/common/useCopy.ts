import { useRef, useState } from "react";

export function useCopy() {
  const [copied, setCopied] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const timers = useRef<Map<string, number>>(new Map());
  const copy = async (key: string, text: string): Promise<boolean> => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setFailed(null);
      const old = timers.current.get(key);
      if (old) window.clearTimeout(old);
      const timer = window.setTimeout(() => {
        timers.current.delete(key);
        setCopied((cur) => (cur === key ? null : cur));
      }, 1600);
      timers.current.set(key, timer);
      return true;
    } catch {
      setCopied(null);
      setFailed(key);
      return false;
    }
  };
  return { copied, failed, copy };
}
