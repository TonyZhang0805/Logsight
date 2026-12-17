import { useCallback, useEffect, useLayoutEffect, useRef } from "react";

const NEAR_BOTTOM_PX = 120;

function isNearBottom(): boolean {
  return (
    window.innerHeight + window.scrollY >=
    document.documentElement.scrollHeight - NEAR_BOTTOM_PX
  );
}

/**
 * Keep the conversation page at the bottom while a reply is growing.
 *
 * The composer is sticky at the end of the page. When the reader has not
 * deliberately scrolled up, scroll to the document end after every content
 * update so the latest answer stays above the composer instead of behind it.
 * The returned callback re-enables following after a new send.
 */
export function useChatAutoScroll(
  conversationId: string | undefined,
  loading: boolean,
  updates: readonly unknown[],
): () => void {
  const followingRef = useRef(true);
  const lastScrollYRef = useRef(0);
  const followNow = useCallback(() => {
    followingRef.current = true;
  }, []);

  useEffect(() => {
    lastScrollYRef.current = window.scrollY;
    const handleScroll = () => {
      const scrollY = window.scrollY;
      const previousScrollY = lastScrollYRef.current;
      lastScrollYRef.current = scrollY;
      if (followingRef.current) {
        if (!isNearBottom()) followingRef.current = false;
      } else if (scrollY > previousScrollY && isNearBottom()) {
        // Only an actual downward scroll means the reader returned to the
        // bottom. A content shrink can clamp the page to the bottom while
        // firing a scroll event; that must not re-enable following.
        followingRef.current = true;
      }
    };
    window.addEventListener("scroll", handleScroll, { passive: true });
    return () => window.removeEventListener("scroll", handleScroll);
  }, []);

  useLayoutEffect(() => {
    followingRef.current = true;
  }, [conversationId]);

  useLayoutEffect(() => {
    if (loading || !followingRef.current) return;
    const scrollingElement = document.scrollingElement ?? document.documentElement;
    scrollingElement.scrollTop = document.documentElement.scrollHeight;
  }, [conversationId, loading, ...updates]);

  return followNow;
}
