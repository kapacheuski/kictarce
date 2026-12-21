/**
 * Copy text to the clipboard.
 *
 * navigator.clipboard is only available in secure contexts (HTTPS or
 * localhost). When the viewer is opened over plain HTTP (e.g. a Tailscale IP
 * or LAN hostname), fall back to the legacy execCommand("copy") path.
 */
export async function copyText(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Permission denied / unfocused document: try the legacy fallback.
    }
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '0';
    area.style.left = '-9999px';
    area.style.opacity = '0';
    const previous = document.activeElement as HTMLElement | null;
    document.body.appendChild(area);
    area.focus();
    area.select();
    area.setSelectionRange(0, area.value.length);
    const ok = document.execCommand('copy');
    area.remove();
    previous?.focus?.();
    return ok;
  } catch {
    return false;
  }
}
