export interface Question {
  kind: "ask";
  id: number;
  method: string;
  path: string;
  headers: Record<string, string>;
  body: ArrayBuffer;
}

export type ToServer = Question | { kind: "start"; runtime: string } | { kind: "cancel"; id: number } | { kind: "reset" };

export type FromServer =
  | { kind: "stage"; stage: string }
  | { kind: "ready"; kept: boolean }
  | { kind: "failed"; reason: string }
  | { kind: "gone" }
  | { kind: "answer"; id: number; status: number; headers: [string, string][]; body: ArrayBuffer };
