import { call, definePlugin, routerHook } from "@decky/api";
import {
  ConnectedNetwork, SignalBars, connectionHealth, operatorName, signalUnits, type MobileDetails,
} from "./connected-network";
import { DialogButton, DialogButtonPrimary, Focusable, PanelSection, PanelSectionRow, TextField, ToggleField } from "@decky/ui";
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";

const labels = {
  connecting: "正在连接移动数据",
  connected: "移动数据已连接",
  disconnecting: "正在断开移动数据",
  disconnected: "移动数据未连接",
  no_sim: "未插入 SIM 卡",
  sim_wait: "正在读取 SIM 卡",
  locked: "SIM 卡已锁定",
  unavailable: "移动通信暂不可用",
};

const networks = { wifi: "Wi‑Fi", mobile: "移动数据", other: "其他网络" };
const registration: Record<string, string> = {
  idle: "未注册", home: "已注册", searching: "正在搜索", denied: "注册被拒绝", roaming: "漫游",
};
const packetService: Record<string, string> = { detached: "未附着", attached: "已附着" };

type Priority = "wifi" | "mobile";
type Network = keyof typeof networks;
type CardState = "active" | "available" | "detected" | "locked" | "absent" | "unknown";
type SimCard = { slot: number; kind: "sim" | "esim"; state: CardState };
type Disclosure = "signal" | "settings";

type Status = MobileDetails & {
  supported: boolean;
  state: keyof typeof labels;
  canDial?: boolean;
  canChoose?: boolean;
  simChoices?: number[];
  selectedSimSlot?: number | null;
  switchableSimSlots?: number[];
  autoFallback?: boolean;
  simCards?: SimCard[];
  preferred?: Priority;
  ipv4?: Network | null;
  ipv6?: Network | null;
  apn?: string;
};

const fallbackCards: readonly SimCard[] = [
  { slot: 1, kind: "sim", state: "unknown" },
  { slot: 2, kind: "esim", state: "unknown" },
];
const priorities = [
  { data: "wifi", label: "Wi‑Fi 优先" },
  { data: "mobile", label: "移动数据优先" },
] as const;
const radioFields = [
  ["rsrp", "参考信号功率"],
  ["rsrq", "参考信号质量"],
  ["rssi", "接收信号强度"],
  ["snr", "信噪比"],
] as const;

function uplink({ ipv4, ipv6 }: Status) {
  if (ipv4 && ipv6 && ipv4 !== ipv6) return "IPv4 " + networks[ipv4] + " · IPv6 " + networks[ipv6];
  const network = ipv4 ?? ipv6;
  return network ? networks[network] : "暂无上网出口";
}

function cardName(card: SimCard) {
  return card.kind === "sim" ? "SIM 卡" : "eSIM 卡";
}

function cardStatus(card: SimCard) {
  switch (card.state) {
    case "active": return "当前使用";
    case "available": return card.kind === "esim" ? "已识别 · 未使用" : "已插入";
    case "detected": return card.kind === "esim" ? "正在读取套餐" : "已插入 · 正在读取";
    case "locked": return "已锁定";
    case "absent": return card.kind === "esim" ? "未启用套餐" : "未插入";
    default: return card.kind === "esim" ? "套餐状态待确认" : "插卡状态待确认";
  }
}

function signalSummary(value: number | undefined, recent: boolean | undefined) {
  if (typeof value !== "number") return "信号待测";
  if (!recent) return "上次信号 " + value + "%";
  return value === 0 ? "无信号" : value >= 75 ? "信号强" : value >= 40 ? "信号中等" : "信号弱";
}

function MobilePanel() {
  const [status, setStatus] = useState<Status>();
  const [offline, setOffline] = useState(false);
  const [pending, setPending] = useState<"dial" | "priority" | "sim" | "fallback">();
  const [error, setError] = useState<string>();
  const [draft, setDraft] = useState<string>();
  const [opened, setOpened] = useState<Disclosure>();
  const connected = status?.state === "connected";
  const simChoices = status?.simChoices ?? [];
  const needsCard = !connected && simChoices.length > 1;
  const apn = draft ?? status?.apn ?? "";
  const validApn = !apn || (apn.length <= 63 && /^[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*$/.test(apn));

  useEffect(() => {
    if (pending) return;
    let mounted = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const current = await call<[], Status>("get_mobile_status");
        if (mounted) {
          setStatus(current);
          setOffline(false);
        }
      } catch {
        if (mounted) setOffline(true);
      } finally {
        if (mounted) timer = setTimeout(poll, 4000);
      }
    }
    void poll();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [pending]);

  async function changeDial() {
    if (offline || !status?.canDial || pending || needsCard || (!connected && !validApn)) return;
    setError(undefined);
    setPending("dial");
    try {
      setStatus(await call<[boolean, string, number | null], Status>("set_dial", !connected, apn, simChoices.length === 1 ? simChoices[0] : null));
      setDraft(undefined);
    } catch {
      setError(connected ? "暂时无法断开移动数据。请稍后重试。" : "未能连接移动数据。请在网络设置里检查 APN。");
    } finally {
      setPending(undefined);
    }
  }

  async function changePriority(priority: Priority) {
    if (offline || pending || !status?.canChoose || status.preferred === priority) return;
    setError(undefined);
    setPending("priority");
    try {
      setStatus(await call<[Priority], Status>("set_network_priority", priority));
    } catch {
      setError("未能切换网络优先级。请稍后重试。");
    } finally {
      setPending(undefined);
    }
  }

  async function switchCard(slot: number) {
    if (offline || pending || status?.selectedSimSlot === slot || !status?.switchableSimSlots?.includes(slot)) return;
    setPending("sim");
    setError(undefined);
    try {
      const result = await call<[number], { status: Status; error?: string }>("set_sim_slot", slot);
      setStatus(result.status);
      if (result.error) {
        const errors: Record<string, string> = {
          unavailable: "这张卡暂不能切换。",
          activation_failed: "基带未能启用所选卡，已恢复原卡。",
          restored: "新卡未能联网，已恢复原卡。",
          registration_failed: "所选卡未能注册，请检查卡状态。",
          restore_failed: "切卡失败，原链接未恢复。请查看当前卡状态。",
        };
        setError(errors[result.error] ?? "暂无法切换移动数据用卡。");
      } else {
        setDraft(undefined);
      }
    } catch {
      setError("没有收到切卡结果，请查看当前卡状态。");
    } finally {
      setPending(undefined);
    }
  }

  async function changeFallback(enabled: boolean) {
    if (offline || pending || status?.preferred === "mobile") return;
    setPending("fallback");
    setError(undefined);
    try {
      setStatus(await call<[boolean], Status>("set_auto_fallback", enabled));
    } catch {
      setError("未能更新自动接续。请检查移动数据后重试。");
    } finally {
      setPending(undefined);
    }
  }

  function toggle(section: Disclosure) {
    setOpened((previous) => previous === section ? undefined : section);
  }

  if (!status?.supported) {
    return <PanelSection><PanelSectionRow><div role="status">
      {status ? "此设备未配置移动通信" : offline ? "暂时无法读取移动通信状态，正在重试" : "正在读取移动通信状态…"}
    </div></PanelSectionRow></PanelSection>;
  }

  const cards = status.simCards ?? fallbackCards;
  const statusText = pending === "sim" ? "正在切换用卡" : offline ? "状态暂无法刷新" : labels[status.state];
  const DialButton = connected ? DialogButton : DialogButtonPrimary;

  return (
    <PanelSection>
      <PanelSectionRow>
        <div data-armada-mobile-summary style={overviewStyle}>
          <div style={sectionRow}>
            <div role="status" style={{ minWidth: 0 }}>
              <div style={operatorStyle}>{status.operator ? operatorName(status.operator) : "移动网络"}</div>
              <div style={{ ...secondaryStyle, marginTop: 3 }}>{statusText}</div>
            </div>
            {status.technology && <span style={technologyStyle}>{status.technology}</span>}
          </div>
          <div style={overviewFooter}>
            <span aria-hidden="true" style={{ color: connected && !offline ? "#8fd3ac" : "#a8bdce" }}>
              <SignalBars value={status.signalPercent} recent={status.signalRecent && !offline} />
            </span>
            <span>{signalSummary(status.signalPercent, status.signalRecent && !offline)}</span>
            <span style={{ ...secondaryStyle, marginInlineStart: "auto" }}>{status.ipv4 || status.ipv6 ? "上网 · " + uplink(status) : uplink(status)}</span>
          </div>
        </div>
      </PanelSectionRow>

      <PanelSectionRow>
        <div style={cardGroup}>
          {cards.map((card) => (
            <div key={card.slot} style={cardRow}>
              <div style={cardNameStyle}>{cardName(card)}</div>
              <span style={{ ...cardValueStyle, color: card.state === "active" ? "#a4e1bf" : secondaryStyle.color }}>
                {cardStatus(card)}
              </span>
            </div>
          ))}
        </div>
      </PanelSectionRow>

      <PanelSectionRow>
        <DialButton style={buttonStyle} onClick={needsCard ? () => setOpened("settings") : changeDial}
          disabled={offline || !!pending || (!needsCard && (!status.canDial || (!connected && !validApn)))}>
          {pending === "dial" ? (connected ? "正在断开…" : "正在连接…")
            : needsCard ? "选择移动数据用卡"
              : connected ? "断开移动数据" : "连接移动数据"}
        </DialButton>
        {error && opened !== "settings" && <div role="alert" style={errorStyle}>{error}</div>}
      </PanelSectionRow>

      <PanelSectionRow>
        <div style={menuGroup}>
          <DisclosureButton label="信号详情" open={opened === "signal"} onClick={() => toggle("signal")} />
          {opened === "signal" && <SignalDetails status={status} />}
          <DisclosureButton label="网络设置" open={opened === "settings"} onClick={() => toggle("settings")} />
          {opened === "settings" && (
            <div style={settingsStyle} data-armada-mobile-settings>
              <div style={secondaryStyle} id="armada-data-sim-label">移动数据用卡</div>
              <Focusable data-armada-sim-picker aria-labelledby="armada-data-sim-label"
                flow-children="right" style={choiceGroupStyle}>
                {cards.map((card) => {
                  const selected = status.selectedSimSlot === card.slot;
                  const canSwitch = status.switchableSimSlots?.includes(card.slot);
                  return (
                    <ChoiceButton key={card.slot} label={cardName(card)} selected={selected}
                      disabled={offline || !!pending || (!selected && !canSwitch)}
                      onClick={() => void switchCard(card.slot)} />
                  );
                })}
              </Focusable>
              {pending === "sim" && <div style={secondaryStyle} role="status">正在切换用卡…</div>}
              <div style={secondaryStyle} id="armada-network-priority-label">优先使用</div>
              <Focusable data-armada-network-priority aria-labelledby="armada-network-priority-label"
                flow-children="right" style={choiceGroupStyle}>
                {priorities.map((priority) => (
                  <ChoiceButton key={priority.data} label={priority.label} selected={status.preferred === priority.data}
                    disabled={offline || !status.canChoose || !!pending}
                    onClick={() => void changePriority(priority.data)} />
                ))}
              </Focusable>
              <ToggleField label="Wi‑Fi 断开后自动接续"
                description={status.preferred === "mobile" ? "选择 Wi‑Fi 优先后可启用"
                  : pending === "fallback" ? "正在更新…" : "由移动数据接管，Wi‑Fi 恢复后切回"}
                checked={status.autoFallback === true}
                disabled={offline || !!pending || !status.canChoose || status.preferred === "mobile"}
                onChange={(enabled) => void changeFallback(enabled)} />
              <TextField label="APN" description={connected ? "断开移动数据后可编辑" : "留空使用运营商默认值，连接时生效"}
                value={apn} disabled={offline || !status.canDial || connected || !!pending}
                onChange={(event) => setDraft(event.currentTarget.value)} />
              {error && <div role="alert" style={errorStyle}>{error}</div>}
              {!validApn && <div role="alert" style={errorStyle}>APN 只接受字母、数字、点和连字符。</div>}
            </div>
          )}
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
}

function ChoiceButton({ label, selected, disabled, onClick }: {
  label: string; selected: boolean; disabled: boolean; onClick: () => void;
}) {
  return <DialogButton style={selected ? { ...choiceButtonStyle, ...selectedChoiceStyle } : choiceButtonStyle}
    aria-pressed={selected} disabled={disabled} onClick={onClick}>
    {selected && <span aria-hidden="true" style={{ marginInlineEnd: 5 }}>✓</span>}
    {label}
  </DialogButton>;
}

function DisclosureButton({ label, open, onClick }: { label: string; open: boolean; onClick: () => void }) {
  return <DialogButton style={{ ...buttonStyle, ...disclosureStyle }} aria-expanded={open} onClick={onClick}>
    <span>{label}</span><span aria-hidden="true" style={{ color: "#a8bdce" }}>{open ? "▴" : "▾"}</span>
  </DialogButton>;
}

function SignalDetails({ status }: { status: Status }) {
  return (
    <dl data-armada-mobile-details style={detailsStyle}>
      {status.technology && <Detail label="网络制式">{status.technology}</Detail>}
      <Detail label="频段">{status.bands?.join(" / ") || "未上报"}</Detail>
      {status.signalTechnology && status.signalTechnology !== status.technology &&
        <Detail label="以下读数来自">{status.signalTechnology}</Detail>}
      {radioFields.map(([key, label]) => {
        const value = status.signal?.[key];
        return <Detail key={key} label={label + " " + key.toUpperCase()}>
          {typeof value === "number" ? value + " " + signalUnits[key] : "未上报"}
        </Detail>;
      })}
      <Detail label="信号质量">{typeof status.signalPercent === "number" ? status.signalPercent + "%" : "未上报"}</Detail>
      <Detail label="注册状态">{registration[status.registration ?? ""] ?? "未上报"}</Detail>
      <Detail label="数据服务">{packetService[status.packetService ?? ""] ?? "未上报"}</Detail>
      {status.state === "connected" && <Detail label="移动数据联网">{connectionHealth(status)}</Detail>}
    </dl>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <div style={detailRow}>
    <dt style={secondaryStyle}>{label}</dt>
    <dd style={detailValue}>{children}</dd>
  </div>;
}

const secondaryStyle: CSSProperties = { color: "#bdcad7", fontSize: 13, lineHeight: 1.45 };
const sectionRow: CSSProperties = { display: "flex", alignItems: "start", justifyContent: "space-between", gap: 10 };
const overviewStyle: CSSProperties = {
  background: "linear-gradient(135deg, #253c4d, #222b38 75%)", color: "#f5f8fa", borderRadius: 9, padding: "13px 12px 11px", marginBottom: 8,
};
const operatorStyle: CSSProperties = { fontSize: 21, fontWeight: 650, lineHeight: 1.2, overflowWrap: "anywhere" };
const technologyStyle: CSSProperties = {
  color: "#bae3f5", background: "#294b5e", borderRadius: 5, padding: "3px 7px", fontWeight: 600, fontSize: 13,
};
const overviewFooter: CSSProperties = {
  display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6, fontSize: 13,
  marginTop: 10, paddingTop: 8, borderTop: "1px solid #405061",
};
const cardGroup: CSSProperties = { display: "grid", gap: 1, background: "#20262f", borderRadius: 7, marginBottom: 8 };
const cardRow: CSSProperties = {
  boxSizing: "border-box", minWidth: 0, display: "flex", alignItems: "center", justifyContent: "space-between",
  gap: 8, padding: "7px 11px", minHeight: 36,
};
const cardNameStyle: CSSProperties = { color: "#eef4fa", fontWeight: 550, whiteSpace: "nowrap" };
const cardValueStyle: CSSProperties = { ...secondaryStyle, minWidth: 0, textAlign: "right", overflowWrap: "anywhere" };
const buttonStyle: CSSProperties = { boxSizing: "border-box", minWidth: 0, width: "100%", minHeight: 40 };
const disclosureStyle: CSSProperties = {
  display: "flex", alignItems: "center", justifyContent: "space-between", paddingInline: 11, textAlign: "left",
};
const menuGroup: CSSProperties = { display: "grid", gap: 5, minWidth: 0, marginTop: 8 };
const detailsStyle: CSSProperties = { borderRadius: 7, background: "#20262f", margin: 0, padding: "4px 11px" };
const detailRow: CSSProperties = {
  ...sectionRow, alignItems: "center", paddingBlock: 5, borderBottom: "1px solid #313a47", fontSize: 13,
};
const detailValue: CSSProperties = {
  margin: 0, minWidth: 0, maxWidth: "57%", overflowWrap: "anywhere",
  textAlign: "right", color: "#ecf2f7", fontVariantNumeric: "tabular-nums",
};
const settingsStyle: CSSProperties = { display: "grid", minWidth: 0, gap: 8, padding: "6px 0" };
const choiceGroupStyle: CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8, marginBottom: 6,
};
const choiceButtonStyle: CSSProperties = { ...buttonStyle, paddingInline: 5 };
const selectedChoiceStyle: CSSProperties = {
  background: "#244f3e", color: "#b5ebcb", boxShadow: "inset 0 0 0 1px #528970", fontWeight: 600,
};
const errorStyle: CSSProperties = { color: "#f6b6b6", marginTop: 6, fontSize: 13 };

const componentName = "armada-mobile-connected-network";

export default definePlugin(() => {
  routerHook.addGlobalComponent(componentName, ConnectedNetwork);
  return {
    name: "移动通信",
    content: <MobilePanel />,
    icon: <span aria-hidden="true">▂▄▆</span>,
    onDismount: () => routerHook.removeGlobalComponent(componentName),
  };
});
