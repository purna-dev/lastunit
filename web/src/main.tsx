import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Zap,
  Route,
  ChartNoAxesCombined,
  Layers,
  ArrowUpRight,
  KeyRound,
  Plus,
  ArrowRight,
  Timer,
  Activity,
  Check,
  RotateCcw,
  ShieldCheck,
  Box,
} from "lucide-react";
import {
  api,
  useAction,
  useLive,
  fmt,
  scenarios,
  type Sale,
  type Receipt,
  type Order,
  type Trace,
} from "./api";
import { Predict } from "./predict";
import "@fontsource-variable/manrope";
import "@fontsource/ibm-plex-mono/500.css";
import "./style.css";

const pages = [
  {
    name: "FlashReserve",
    icon: Zap,
    title: "Inventory",
    subtitle: "Reserve a unit or send competing requests to the same sale.",
  },
  {
    name: "OrderFlow",
    icon: Route,
    title: "Checkout trace",
    subtitle:
      "Follow a simulated payment through its workers, retries and refunds.",
  },
  {
    name: "PredictOps",
    icon: ChartNoAxesCombined,
    title: "Delivery risk",
    subtitle:
      "Estimate the chance of a late delivery and investigate the contributing factors.",
  },
];
const readPage = () =>
  Math.max(
    0,
    pages.findIndex((p) => location.hash.slice(1) === p.name),
  );
function App() {
  const [page, setPage] = useState(readPage);
  const [health, setHealth] = useState<{
    auth: boolean;
    generation: boolean;
  }>();
  const [ask, setAsk] = useState(false);
  const [key, setKey] = useState("");
  const [order, pick] = useState(sessionStorage.getItem("lu-order") || "");
  function select(id: string) {
    sessionStorage.setItem("lu-order", id);
    pick(id);
  }
  useEffect(() => {
    const change = () => {
      setPage(readPage());
      window.scrollTo(0, 0);
    };
    const login = () => setAsk(true);
    addEventListener("hashchange", change);
    addEventListener("need-key", login);
    function check() {
      api<{ auth: boolean; generation: boolean }>("/health")
        .then((h) => {
          setHealth(h);
          if (h.auth && !sessionStorage.getItem("lu-key")) login();
        })
        .catch(() => setHealth(undefined));
    }
    check();
    const timer = setInterval(check, 15000);
    return () => {
      clearInterval(timer);
      removeEventListener("hashchange", change);
      removeEventListener("need-key", login);
    };
  }, []);
  return (
    <>
      <header>
        <div className="bar shell">
          <div className="brand">
            <Layers size={25} strokeWidth={2.6} />
            LastUnit
          </div>
          <nav>
            {pages.map(({ name, icon: Icon }, i) => (
              <a
                className={i === page ? "chosen" : ""}
                key={name}
                href={"#" + name}
              >
                <Icon size={16} />
                {name}
              </a>
            ))}
          </nav>
          <div className="right">
            <small className={health ? "connected" : "disconnected"}>
              {health ? "API online" : "Connecting"}
            </small>
            {health?.auth && (
              <button
                aria-label="Change access key"
                onClick={() => setAsk(true)}
              >
                <KeyRound size={16} />
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="shell">
        <div className="intro">
          <div>
            <div className="eyebrow">Operations / 0{page + 1}</div>
            <h1>{pages[page].title}</h1>
            <p>{pages[page].subtitle}</p>
          </div>
          <a className="docs" href="/docs" target="_blank" rel="noreferrer">
            API docs <ArrowUpRight size={15} />
          </a>
        </div>
        {ask ? (
          <form
            className="panel inline"
            onSubmit={(e) => {
              e.preventDefault();
              sessionStorage.setItem("lu-key", key);
              setAsk(false);
              setKey("");
              location.reload();
            }}
          >
            <label>
              Demo access key
              <input
                type="password"
                value={key}
                onChange={(e) => setKey(e.target.value)}
                required
              />
            </label>
            <button>Connect</button>
          </form>
        ) : page === 0 ? (
          <Reserve
            openOrder={(id) => {
              select(id);
              location.hash = "OrderFlow";
            }}
          />
        ) : page === 1 ? (
          <Orders id={order} select={select} />
        ) : (
          <Predict external={!!health?.generation} />
        )}
        <footer>
          LastUnit / Commerce systems lab{" "}
          <span>Simulated purchases · No real charges</span>
        </footer>
      </main>
    </>
  );
}
function Reserve({ openOrder }: { openOrder: (id: string) => void }) {
  const [sale, setSale] = useState(localStorage.getItem("lu-sale") || "");
  const [name, setName] = useState("Studio headphones");
  const [qty, setQty] = useState(12);
  const [ttl, setTtl] = useState(180);
  const [buyer, setBuyer] = useState("asha");
  const [mode, setMode] = useState("success");
  const [editing, edit] = useState(!sale);
  const [sending, setSending] = useState(false);
  const [filter, filterBy] = useState("");
  const { data: sales, refresh: reloadSales } = useLive<
    Pick<Sale, "id" | "name">[]
  >("sales", 15000);
  const { busy, notice, run, failed } = useAction();
  const {
    data: s,
    error,
    refresh,
  } = useLive<Sale>(
    sale
      ? "sales/" + sale + (filter ? "?buyer=" + encodeURIComponent(filter) : "")
      : "",
    1400,
  );
  const url = "sales/" + sale + "/holds";
  function switchSale(id: string) {
    localStorage.setItem("lu-sale", id);
    setSale(id);
    filterBy("");
    edit(false);
  }
  async function start() {
    const drop = await api<Sale>("sales", { name, stock: qty, ttl });
    switchSale(drop.id);
    await reloadSales();
    return "Sale created. Try a reservation or run a race.";
  }
  async function burst() {
    setSending(true);
    try {
      const suffix = crypto.randomUUID().slice(0, 8);
      const r = await Promise.allSettled(
        Array.from({ length: 20 }, (_, i) =>
          api<Receipt>(url, { buyer: "race-" + suffix + "-" + (i + 1) }),
        ),
      );
      await refresh();
      const held = r.filter((a) => a.status === "fulfilled").length;
      const refused = r.filter(
        (a) => a.status === "rejected" && a.reason.message === "Sold out",
      ).length;
      return (
        held +
        " holds · " +
        refused +
        " sold out · " +
        (20 - held - refused) +
        " errors"
      );
    } finally {
      setSending(false);
    }
  }
  const receipts = s?.receipts || [];
  return (
    <>
      <div className="grid">
        <section className="panel dark">
          <div className="line">
            <span className="mono">
              <Box size={17} /> {s ? s.name : "New sale"}
            </span>
            {s && (
              <span className="pill">
                <ShieldCheck size={15} />
                {s.balanced ? "Balanced" : "Check stock"}
              </span>
            )}
          </div>
          <div className="count">
            {s ? s.available : "—"}
            <span>/ {s ? s.initial : "—"} units left</span>
          </div>
          <div className="tiles" aria-label="Stock distribution">
            {Array.from({ length: Math.min(60, s?.initial || 12) }, (_, i) => {
              const x =
                (i * (s?.initial || 12)) / Math.min(60, s?.initial || 12);
              return (
                <i
                  key={i}
                  className={
                    !s
                      ? "blank"
                      : x < s.available
                        ? "mint"
                        : x < s.available + s.held
                          ? "orange"
                          : "slate"
                  }
                />
              );
            })}
          </div>
          <div className="legend">
            <span>
              <i className="mint" />
              Available <b>{s?.available ?? 0}</b>
            </span>
            <span>
              <i className="orange" />
              Held <b>{s?.held ?? 0}</b>
            </span>
            <span>
              <i className="slate" />
              Sold <b>{s?.sold ?? 0}</b>
            </span>
          </div>
          <div className="line foot">
            <span>
              <Timer size={16} /> {s ? s.ttl : ttl}s hold window
            </span>
            {s && <span title={s.id}>#{s.id.slice(0, 8)}</span>}
          </div>
        </section>
        <section className="panel">
          <div className="line">
            <h2>{editing ? "Create a sale" : "Reserve stock"}</h2>
            {sale && (
              <button
                className="link"
                disabled={busy}
                onClick={() => edit(!editing)}
              >
                {editing ? (
                  "Back"
                ) : (
                  <>
                    <Plus size={15} />
                    New sale
                  </>
                )}
              </button>
            )}
          </div>
          {editing ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                run(start);
              }}
            >
              <label>
                Product name
                <input
                  value={name}
                  maxLength={55}
                  required
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <div className="cols">
                <label>
                  Starting stock
                  <input
                    type="number"
                    value={qty || ""}
                    min={1}
                    max={10000}
                    required
                    onChange={(e) => setQty(+e.target.value)}
                  />
                </label>
                <label>
                  Hold time, seconds
                  <input
                    type="number"
                    min={10}
                    max={3600}
                    value={ttl || ""}
                    required
                    onChange={(e) => setTtl(+e.target.value)}
                  />
                </label>
              </div>
              <button className="wide" disabled={busy}>
                Start sale <ArrowRight size={16} />
              </button>
            </form>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  const h = await api<Receipt>(url, { buyer });
                  await refresh();
                  return (
                    h.buyer +
                    " · " +
                    h.status +
                    " · receipt " +
                    h.id.slice(0, 8)
                  );
                });
              }}
            >
              <label>
                Buyer ID
                <input
                  value={buyer}
                  required
                  pattern="[A-Za-z0-9_\-]+"
                  maxLength={36}
                  onChange={(e) => setBuyer(e.target.value)}
                />
              </label>
              <div className="cols">
                <button disabled={busy || !s}>Reserve one</button>
                <button
                  className="secondary"
                  disabled={busy || !s}
                  type="button"
                  onClick={() => run(burst)}
                >
                  <Zap size={15} />
                  {sending ? "Racing…" : "Race 20 buyers"}
                </button>
              </div>
              <p className="hint">
                Repeat a buyer ID to retrieve its original receipt. Use a new ID
                after expiry.
              </p>
            </form>
          )}
          {sales && sales.length > 0 && (
            <label className="lower">
              Recent sales
              <select
                disabled={busy}
                value={sale}
                onChange={(e) => {
                  const id = e.target.value;
                  run(async () => switchSale(id));
                }}
              >
                {!sales.some((item) => item.id === sale) && (
                  <option disabled value={sale}>
                    {sale ? "Current sale" : "Open a sale"}
                  </option>
                )}
                {sales.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} · #{item.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(error || notice) && (
            <p role="status" className={error || failed ? "err" : "result"}>
              {error || notice}
            </p>
          )}
        </section>
      </div>
      <section className="panel lower">
        <div className="line">
          <div>
            <h2>Reservation ledger</h2>
            <p className="hint">
              {filter
                ? "Showing the receipt for " + filter + "."
                : "Showing the latest 120 receipts."}{" "}
              Processing units count as held.
            </p>
          </div>
          <label className="select">
            Checkout scenario
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              {Object.entries(scenarios).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
        </div>
        {sale && (
          <form
            className="inline"
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              filterBy(String(data.get("filter") || ""));
            }}
          >
            <input
              key={sale + filter}
              aria-label="Find buyer"
              name="filter"
              placeholder="Find an exact buyer ID, including older receipts"
              defaultValue={filter}
              pattern="[A-Za-z0-9_\-]+"
              maxLength={36}
            />
            <button disabled={busy} className="secondary">
              Find receipt
            </button>
            {filter && (
              <button
                disabled={busy}
                type="button"
                className="link"
                onClick={() => filterBy("")}
              >
                Show latest
              </button>
            )}
          </form>
        )}
        {receipts.length ? (
          <div className="table">
            <table>
              <thead>
                <tr>
                  <th>Buyer</th>
                  <th>Receipt</th>
                  <th>Status</th>
                  <th>Remaining</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {receipts.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <strong>{h.buyer}</strong>
                    </td>
                    <td className="mono">{h.id.slice(0, 8)}</td>
                    <td>
                      <span className={"tag " + h.status}>{h.status}</span>
                    </td>
                    <td>
                      {h.status === "held"
                        ? Math.max(
                            0,
                            Math.ceil(
                              (Date.parse(h.expires) -
                                Date.parse(s!.server_time)) /
                                1000,
                            ),
                          ) + "s"
                        : "—"}
                    </td>
                    <td>
                      {h.order_id ? (
                        <button
                          className="link"
                          onClick={() => openOrder(h.order_id!)}
                        >
                          View order <ArrowRight size={14} />
                        </button>
                      ) : h.status === "held" ? (
                        <div className="buttons">
                          <button
                            className="link"
                            disabled={busy}
                            onClick={() =>
                              run(async () => {
                                await api(url + "/" + h.id + "/release", {});
                                await refresh();
                                return "Unit released";
                              })
                            }
                          >
                            Release
                          </button>
                          <button
                            className="mini"
                            disabled={busy}
                            onClick={() =>
                              run(async () => {
                                const o = await api<Order>("orders", {
                                  hold: h.id,
                                  scenario: mode,
                                });
                                openOrder(o.id);
                              })
                            }
                          >
                            Checkout <ArrowRight size={14} />
                          </button>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">
            <Activity />
            <h3>{filter ? "No matching receipt" : "No reservations yet"}</h3>
            <p>
              {filter
                ? "Check the exact buyer ID and sale."
                : !s
                  ? "Start a sale to open the inventory."
                  : "Reserve one unit to see who holds it."}
            </p>
          </div>
        )}
      </section>
    </>
  );
}
function Orders({ id, select }: { id: string; select: (id: string) => void }) {
  const [parked, showParked] = useState(false);
  const {
    data: list,
    error,
    refresh: reloadOrders,
  } = useLive<Order[]>(parked ? "orders?parked=true" : "orders");
  const {
    data: o,
    error: problem,
    refresh,
  } = useLive<Trace>(id ? "orders/" + id : "", 1100);
  const { busy, notice, run } = useAction();
  useEffect(() => {
    if (!id && list?.[0]) select(list[0].id);
  }, [list, id]);
  return (
    <>
      <div className="grid orders">
        <section className="panel">
          <div className="line">
            <h2>{parked ? "Parked orders" : "Recent orders"}</h2>
            <a className="link" href="#FlashReserve">
              New checkout
            </a>
          </div>
          <button
            className="link"
            disabled={busy}
            onClick={() => showParked(!parked)}
          >
            {parked ? "Show recent orders" : "Show parked orders"}
          </button>
          {error && <p className="err">{error}</p>}
          <div className="stack">
            {list?.map((r) => (
              <button
                key={r.id}
                className={"record " + (id === r.id ? "selected" : "")}
                disabled={busy}
                onClick={() => select(r.id)}
              >
                <div>
                  <b>{r.buyer}</b>
                  <small>
                    {scenarios[r.scenario]} · {fmt(r.created)}
                  </small>
                </div>
                <span className={"tag " + r.status}>
                  {r.stalled ? "Parked" : r.status}
                </span>
              </button>
            ))}
          </div>
          {list?.length === 0 && (
            <p>
              {parked
                ? "No parked orders."
                : "Reserve a unit in FlashReserve and choose Checkout."}
            </p>
          )}
        </section>
        <section className="panel">
          {problem && <p className="err">{problem}</p>}
          {o ? (
            <>
              <div className="line">
                <h2>{o.name}</h2>
                <span className="mono">#{o.id.slice(0, 8)}</span>
              </div>
              <p>
                {o.buyer} · {scenarios[o.scenario]}
              </p>
              <p className="hint">
                {o.notification
                  ? "Demo inbox · " + o.notification
                  : "Receipt pending"}
              </p>
              <div className="stats">
                <span>
                  Inventory<b>{o.inventory}</b>
                </span>
                <span>
                  Charges
                  <b>{o.ledger.filter((x) => x.kind === "charge").length}</b>
                </span>
                <span>
                  Refunds
                  <b>{o.ledger.filter((x) => x.kind === "refund").length}</b>
                </span>
              </div>
              <h3>Event timeline</h3>
              <ol>
                {o.timeline.map((e, i) => (
                  <li key={i}>
                    <i>
                      <Check size={12} />
                    </i>
                    <div>
                      <b>{e.event}</b>
                      <small>
                        {e.role} · {fmt(e.created)}
                      </small>
                    </div>
                  </li>
                ))}
              </ol>
              {o.jobs.some((j) => j.state === "dead") && (
                <button
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      await api("orders/" + o.id + "/replay", {});
                      await Promise.all([refresh(), reloadOrders()]);
                    })
                  }
                >
                  <RotateCcw size={15} />
                  Restore and replay
                </button>
              )}
              <p role="status">{notice}</p>
              <details>
                <summary>Worker attempts</summary>
                {o.jobs.map((j) => (
                  <p key={j.task}>
                    {j.task} · {j.attempts} · {j.state}
                    {j.replays > 0 && " · replays " + j.replays}
                  </p>
                ))}
              </details>
            </>
          ) : (
            <div className="empty">
              <Route />
              <h3>Select an order</h3>
              <p>Track the inventory, payment and notification events here.</p>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
