import { ChevronDown, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import type { User } from "./api";

const ICON = { size: 20, strokeWidth: 1.75, "aria-hidden": true } as const;

/** Your name at the top right, which opens your account, the admin page and logging out. */
export function AccountMenu({ user, onLogOut }: { user: User; onLogOut: () => void }) {
  const [open, setOpen] = useState(false);
  const wrapper = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const name = user.username ?? user.email;
  const close = () => setOpen(false);

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: Event) {
      if (!wrapper.current?.contains(event.target as Node)) setOpen(false);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("focusin", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  return (
    <div ref={wrapper} className="account">
      <button
        ref={button}
        type="button"
        className="account-button"
        title={name}
        aria-expanded={open}
        aria-controls="account-menu"
        onClick={() => setOpen(!open)}
      >
        <span className="avatar" aria-hidden="true">
          {name[0]?.toUpperCase()}
        </span>
        <span className="account-name">{name}</span>
        <ChevronDown {...ICON} size={18} />
      </button>
      {open && (
        <div id="account-menu" className="account-menu">
          <Link to="/account" onClick={close}>
            <UserRound {...ICON} />
            Your account
          </Link>
          {user.is_admin && (
            <Link to="/admin" onClick={close}>
              <ShieldCheck {...ICON} />
              Admin page
            </Link>
          )}
          <button
            type="button"
            onClick={() => {
              close();
              onLogOut();
            }}
          >
            <LogOut {...ICON} />
            Log out
          </button>
        </div>
      )}
    </div>
  );
}
