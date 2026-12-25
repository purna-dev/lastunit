import { useState } from "react";
import { ArrowRight, Upload, FileDown, Send, Sparkles } from "lucide-react";
import {
  api,
  useAction,
  useLive,
  pct,
  type Explanation,
  type Model,
  type SnapshotReview,
  type Score,
} from "./api";

const fields = [
  ["distance_km", "Distance (km)", 0, 300],
  ["queue_depth", "Queued orders", 0, 1000],
  ["rain_mm", "Rain (mm)", 0, 500],
  ["promised_min", "Promise (min)", 1, 1440],
] as const;
export function Predict({ external }: { external: boolean }) {
  const { data, error, refresh } = useLive<Model[]>("models", 0);
  const active = data?.find((x) => x.active);
  const { busy, notice, failed, run } = useAction();
  const [inputs, change] = useState({
    distance_km: 19,
    queue_depth: 35,
    rain_mm: 8,
    promised_min: 60,
  });
  const [result, scored] = useState<Score>();
  const [answer, explain] = useState<Explanation>();
  const [question, ask] = useState("How could we reduce the delay risk?");
  const [file, upload] = useState<File>();
  const [review, setReview] = useState<SnapshotReview>();
  const reset = () => {
    scored(undefined);
    explain(undefined);
  };
  const m = active?.metrics;
  return (
    <>
      <div className="grid">
        <section className="panel">
          <div className="line">
            <h2>Delivery scenario</h2>
            {active && <span className="tag">Model v{active.version}</span>}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                explain(undefined);
                scored(await api<Score>("models/predict", inputs));
                await refresh();
              });
            }}
          >
            <div className="fields">
              {fields.map(([key, name, min, max]) => (
                <label key={key}>
                  {name}
                  <input
                    type="number"
                    disabled={busy}
                    step="any"
                    min={min}
                    max={max}
                    required
                    value={Number.isNaN(inputs[key]) ? "" : inputs[key]}
                    onChange={(e) => {
                      reset();
                      change({ ...inputs, [key]: e.target.valueAsNumber });
                    }}
                  />
                </label>
              ))}
            </div>
            <button className="wide" disabled={busy || !active}>
              Estimate risk <ArrowRight size={16} />
            </button>
          </form>
        </section>
        <section className="panel dark">
          <div className="line">
            <span className="mono">
              <Sparkles size={16} />
              Late delivery probability
            </span>
            <span className="pill">{active?.source || "Loading"}</span>
          </div>
          <div className="count">
            {result ? pct(result.risk) : "—"}
            <span>
              {result ? "model v" + result.version : "Run a prediction"}
            </span>
          </div>
          {result ? (
            Object.entries(result.effects).map(([key, v]) => (
              <div className="effect" key={key}>
                <span>{key}</span>
                <div>
                  <i
                    className={v > 0 ? "orange" : "mint"}
                    style={{ width: Math.min(100, Math.abs(v) * 24) + "%" }}
                  />
                </div>
                <b>
                  {v > 0 ? "+" : ""}
                  {v.toFixed(2)}
                </b>
              </div>
            ))
          ) : (
            <p>
              Estimate risk at checkout using four inputs. Use the sample as a
              learning exercise before trying your own data.
            </p>
          )}
          {result && (
            <small>
              Contribution to log odds relative to average inputs. Positive
              values raise risk.
            </small>
          )}
        </section>
      </div>
      {(notice || error) && (
        <p role="status" className={failed || error ? "err" : "result"}>
          {error || notice}
        </p>
      )}
      <section className="panel lower">
        <div className="line">
          <h2>Investigate this scenario</h2>
          <span className="tag">
            {answer?.mode || (external ? "LLM enabled" : "Local retrieval")}
          </span>
        </div>
        <p className="hint">
          {external
            ? "The question, model output and runbook excerpts go to your configured provider."
            : "Search the local runbooks for guidance. No language model is connected."}
        </p>
        <form
          className="inline"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const a = await api<Explanation>("models/ask", {
                ...inputs,
                question,
              });
              scored(a.prediction);
              explain(a);
              await refresh();
            });
          }}
        >
          <input
            aria-label="Runbook question"
            disabled={busy}
            required
            minLength={2}
            maxLength={400}
            value={question}
            onChange={(e) => {
              explain(undefined);
              ask(e.target.value);
            }}
          />
          <button disabled={busy || !active}>
            <Send size={15} />
            Ask
          </button>
        </form>
        {answer && (
          <div className="response">
            <p>{answer.answer}</p>
            <details>
              <summary>Retrieved sources</summary>
              {answer.references.map((d) => (
                <p key={d.title}>
                  <b>{d.title}</b> · {d.advice}
                </p>
              ))}
            </details>
          </div>
        )}
      </section>
      <section className="panel lower">
        <div className="line">
          <div>
            <h2>Model registry</h2>
            <p className="hint">
              Chronological 80/20 split · {m?.train} training rows · {m?.test}{" "}
              evaluation rows
            </p>
          </div>
          <button
            className="link"
            disabled={busy}
            onClick={() =>
              run(async () => {
                const data = await api<string>(
                  "models/sample.csv",
                  undefined,
                  true,
                );
                const a = document.createElement("a");
                a.href = URL.createObjectURL(
                  new Blob([data], { type: "text/csv" }),
                );
                a.download = "orders.csv";
                a.click();
                setTimeout(() => URL.revokeObjectURL(a.href), 2000);
              })
            }
          >
            <FileDown size={17} />
            Sample CSV
          </button>
        </div>
        {m && (
          <div className="stats">
            <span>
              Precision<b>{pct(m.precision)}</b>
            </span>
            <span>
              Recall<b>{pct(m.recall)}</b>
            </span>
            <span>
              F1 score<b>{pct(m.f1)}</b>
            </span>
          </div>
        )}
        <p className="hint">
          Choose a complete CSV or XLSX snapshot with 50–5,000 de-identified
          rows. Preview changes by order ID before updating the active model.
        </p>
        <form
          className="inline"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              if (!file) return;
              const form = new FormData();
              form.append("file", file);
              if (!review) {
                setReview(await api<SnapshotReview>("models/preview", form));
                return;
              }
              const params = new URLSearchParams({
                base_version: String(review.base_version),
                reviewed: review.fingerprint,
              });
              setReview(undefined);
              const response = await api<{ version: number; skipped: boolean }>(
                "models/train?" + params,
                form,
              );
              reset();
              await refresh();
              return (
                (response.skipped
                  ? "Reused existing model v"
                  : "Trained model v") + response.version
              );
            });
          }}
        >
          <input
            type="file"
            required
            disabled={busy}
            aria-label="Training file"
            accept=".xlsx,.csv"
            onChange={(e) => {
              setReview(undefined);
              upload(e.target.files?.[0]);
            }}
          />
          <button disabled={busy || !file}>
            <Upload size={16} />
            {busy && file
              ? "Working…"
              : !review
                ? "Preview changes"
                : review.reuse
                  ? "Reuse model v" + review.reuse
                  : "Train model"}
          </button>
        </form>
        {review && (
          <div className="review" role="status">
            <b>Compared with model v{review.base_version}</b>
            <p>
              {review.added} added · {review.updated} updated · {review.removed}{" "}
              removed · {review.unchanged} unchanged
            </p>
            <p className="hint">
              {review.reuse
                ? "This snapshot matches a saved version. Reuse it without training."
                : "Training will activate a new version. Previous versions remain available."}
              {review.removed > 0 &&
                " Missing IDs will be excluded from this snapshot."}
            </p>
          </div>
        )}
        <div className="table">
          <table>
            <thead>
              <tr>
                <th>Version</th>
                <th>Source</th>
                <th>Rows</th>
                <th>F1</th>
                <th>Scores served</th>
                <th>Mean risk</th>
                <th>Pipeline</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {data?.map((v) => (
                <tr key={v.version}>
                  <td>v{v.version}</td>
                  <td>{v.source}</td>
                  <td>{v.metrics.rows}</td>
                  <td>{pct(v.metrics.f1)}</td>
                  <td>{v.predictions}</td>
                  <td>{v.mean_risk == null ? "—" : pct(v.mean_risk)}</td>
                  <td className="mono">{v.pipeline}</td>
                  <td>
                    {v.active ? (
                      <span className="tag complete">Active</span>
                    ) : (
                      <button
                        className="link"
                        disabled={busy}
                        onClick={() =>
                          run(async () => {
                            await api("models/" + v.version + "/activate", {});
                            setReview(undefined);
                            reset();
                            await refresh();
                            return "Activated model v" + v.version;
                          })
                        }
                      >
                        Activate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
