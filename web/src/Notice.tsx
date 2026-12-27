import type { ReactNode } from "react";
import { Link } from "react-router";

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="notice">
      <h1>{title}</h1>
      {children ? <p>{children}</p> : <Link to="/">Go to Home</Link>}
    </div>
  );
}
