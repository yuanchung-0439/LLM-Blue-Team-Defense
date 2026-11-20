export function ignoreShortcut(event: KeyboardEvent) {
  const editable = "input, textarea, select, [contenteditable]:not([contenteditable='false']), [role='textbox']"
  return event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey
    || event.isComposing || (event.target instanceof Element && Boolean(event.target.closest(editable)))
    || Boolean(document.activeElement?.closest(editable))
}
