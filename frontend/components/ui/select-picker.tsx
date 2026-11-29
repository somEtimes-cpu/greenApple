"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { createPortal } from "react-dom";

type Choice = { value: string; label: string; disabled: boolean };
type Picker = {
  select: HTMLSelectElement;
  choices: Choice[];
  active: number;
  label: string | undefined;
};

// The top layer escapes clipping and stacking; without it the list is just fixed.
const topLayer = typeof HTMLElement !== "undefined" && "showPopover" in HTMLElement.prototype;
// Every key that opens the native menu: F4 (and Alt+arrows) on Windows and Linux.
const OPEN_KEYS = new Set([" ", "Enter", "ArrowDown", "ArrowUp", "F4"]);
const GAP = 6;
const EDGE = 8;

function pickable(target: EventTarget | null) {
  return target instanceof HTMLSelectElement && !target.multiple && target.size <= 1
    ? target
    : null;
}

function readChoices(select: HTMLSelectElement): Choice[] {
  return Array.from(select.options)
    .filter((option) => !option.hidden)
    .map((option) => ({
      value: option.value,
      label: option.label || option.text,
      disabled:
        option.disabled ||
        (option.parentElement instanceof HTMLOptGroupElement && option.parentElement.disabled),
    }));
}

function step(choices: Choice[], from: number, by: 1 | -1) {
  for (let i = from + by; i >= 0 && i < choices.length; i += by) {
    if (!choices[i].disabled) return i;
  }
  return from;
}

/** Fires the same events as a native pick, so React and form libraries see a change. */
function commit(select: HTMLSelectElement, value: string) {
  if (select.value === value) return;
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set?.call(select, value);
  select.dispatchEvent(new Event("input", { bubbles: true }));
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

/**
 * Replaces the browser's option menu for every single-choice <select> with one in the
 * app's style. The native <select> stays the real control: its label, value, form
 * submission and arrow-key behaviour are unchanged. Touch keeps the phone's picker.
 */
export function SelectPickerScope() {
  const [picker, setPicker] = useState<Picker | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const pointerType = useRef("mouse");
  const typed = useRef({ text: "", at: 0 });
  const id = useId();
  const openRef = useRef<HTMLSelectElement | null>(null);
  useLayoutEffect(() => {
    openRef.current = picker?.select ?? null;
  });

  useEffect(() => {
    function open(select: HTMLSelectElement) {
      const choices = readChoices(select);
      if (select.disabled || choices.length === 0) return;
      const selected = choices.findIndex((choice) => choice.value === select.value);
      setPicker({
        select,
        choices,
        active: selected >= 0 ? selected : step(choices, -1, 1),
        label:
          select.labels?.[0]?.textContent?.trim() || select.getAttribute("aria-label") || undefined,
      });
    }
    function close(refocus: boolean) {
      const select = openRef.current;
      setPicker(null);
      if (refocus) select?.focus();
    }
    const onPointerDown = (event: PointerEvent) => {
      pointerType.current = event.pointerType;
      const open = openRef.current;
      const inside = listRef.current?.contains(event.target as Node);
      if (open && !inside && event.target !== open) close(false);
    };
    const onMouseDown = (event: MouseEvent) => {
      const select = pickable(event.target);
      if (!select || event.button !== 0 || pointerType.current === "touch") return;
      event.preventDefault();
      select.focus();
      if (openRef.current === select) close(true);
      else open(select);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      const select = pickable(event.target);
      if (!select || openRef.current || event.ctrlKey || event.metaKey) return;
      if (!OPEN_KEYS.has(event.key)) return;
      event.preventDefault();
      open(select);
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("mousedown", onMouseDown, true);
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("mousedown", onMouseDown, true);
      document.removeEventListener("keydown", onKeyDown, true);
    };
  }, []);

  const select = picker?.select;
  useEffect(() => {
    if (!select) return;
    select.setAttribute("aria-expanded", "true");
    select.setAttribute("aria-controls", id);
    return () => {
      select.removeAttribute("aria-expanded");
      select.removeAttribute("aria-controls");
    };
  }, [select, id]);

  // Keep the list against the select, flipping up when there is no room below.
  useLayoutEffect(() => {
    const list = listRef.current;
    if (!list || !select) return;
    if (topLayer) list.showPopover();
    function place() {
      if (!list || !select) return;
      const rect = select.getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight) {
        setPicker(null);
        return;
      }
      const below = window.innerHeight - rect.bottom - GAP - EDGE;
      const above = rect.top - GAP - EDGE;
      const up = below < Math.min(320, list.scrollHeight) && above > below;
      const width = Math.min(Math.max(rect.width, 180), window.innerWidth - 2 * EDGE);
      Object.assign(list.style, {
        left: `${Math.max(EDGE, Math.min(rect.left, window.innerWidth - width - EDGE))}px`,
        width: `${width}px`,
        maxHeight: `${Math.max(120, Math.min(320, up ? above : below))}px`,
        top: up ? "auto" : `${rect.bottom + GAP}px`,
        bottom: up ? `${window.innerHeight - rect.top + GAP}px` : "auto",
      });
    }
    const onScroll = (event: Event) => {
      if (!list.contains(event.target as Node)) place();
    };
    place();
    list.focus({ preventScroll: true });
    document.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", place);
    return () => {
      document.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", place);
    };
  }, [select]);

  const active = picker?.active;
  useEffect(() => {
    if (active === undefined) return;
    document.getElementById(`${id}-${active}`)?.scrollIntoView?.({ block: "nearest" });
  }, [active, id]);

  if (!picker) return null;
  const { choices } = picker;
  const choose = (index: number) => {
    const choice = choices[index];
    if (!choice || choice.disabled) return;
    setPicker(null);
    picker.select.focus();
    commit(picker.select, choice.value);
  };
  const moveTo = (index: number) => setPicker({ ...picker, active: index });
  const onKeyDown = (event: ReactKeyboardEvent) => {
    const last = step(choices, choices.length, -1);
    const first = step(choices, -1, 1);
    const moves: Record<string, () => void> = {
      ArrowDown: () => moveTo(step(choices, picker.active, 1)),
      ArrowUp: () => moveTo(step(choices, picker.active, -1)),
      Home: () => moveTo(first),
      End: () => moveTo(last),
      PageDown: () => moveTo(Math.min(last, picker.active + 8)),
      PageUp: () => moveTo(Math.max(first, picker.active - 8)),
      Enter: () => choose(picker.active),
      " ": () => choose(picker.active),
      Escape: () => {
        setPicker(null);
        picker.select.focus();
      },
      Tab: () => {
        setPicker(null);
        picker.select.focus();
      },
    };
    const typing = event.timeStamp - typed.current.at < 600;
    const move = moves[event.key];
    if (move && !(event.key === " " && typing)) {
      event.preventDefault();
      event.stopPropagation();
      move();
      return;
    }
    // Type to jump, like the native menu.
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    const text = (typing ? typed.current.text : "") + event.key.toLowerCase();
    typed.current = { text, at: event.timeStamp };
    const order = choices.map(
      (_, i) => (picker.active + (text.length > 1 ? 0 : 1) + i) % choices.length,
    );
    const match = order.find(
      (i) => !choices[i].disabled && choices[i].label.toLowerCase().startsWith(text),
    );
    if (match !== undefined) moveTo(match);
  };

  // Inside a modal dialog, only the dialog's own subtree stays interactive.
  const host = picker.select.closest("dialog") ?? document.body;
  return createPortal(
    <div
      ref={listRef}
      id={id}
      className="select-picker"
      role="listbox"
      tabIndex={-1}
      popover={topLayer ? "manual" : undefined}
      aria-label={picker.label}
      aria-activedescendant={`${id}-${picker.active}`}
      onKeyDown={onKeyDown}
    >
      {choices.map((choice, index) => (
        <div
          key={index}
          id={`${id}-${index}`}
          role="option"
          aria-selected={choice.value === picker.select.value}
          aria-disabled={choice.disabled || undefined}
          data-active={index === picker.active || undefined}
          onPointerMove={() => {
            if (index !== picker.active && !choice.disabled) moveTo(index);
          }}
          onClick={() => choose(index)}
        >
          {choice.label}
        </div>
      ))}
    </div>,
    host,
  );
}
