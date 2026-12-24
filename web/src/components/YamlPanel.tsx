import { useEffect, useState } from "react";
import { api, saveBlob } from "../api";
import type { Schema } from "../types";

export function YamlPanel({ schema }: { schema: Schema }) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    api.toYaml(schema).then((r) => current && (setText(r.yaml), setError(null)), (e: Error) => current && setError(e.message));
    return () => { current = false; };
  }, [schema]);
  return (
    <div className="stack">
      {error ? <p role="alert" className="error">{error}</p> : <pre className="code">{text}</pre>}
      <button type="button" disabled={!text} onClick={() => saveBlob(new Blob([text], { type: "text/yaml" }), "schema.yaml")}>Download schema.yaml</button>
    </div>
  );
}
