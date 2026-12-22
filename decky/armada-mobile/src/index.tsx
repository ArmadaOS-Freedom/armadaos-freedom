import { call, definePlugin, routerHook } from "@decky/api";
import {
  ConnectedNetwork, InternetIndicator, SignalBars, connectionHealth, internetLabel,
  operatorName, signalUnits, type MobileDetails,
} from "./connected-network";
import { DialogButton, DialogButtonPrimary, Focusable, PanelSection, PanelSectionRow, TextField } from "@decky/ui";
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";

const labels = {
  connecting: "正在拨号",
  connected: "移动数据已连接",
  disconnecting: "正在断开",
  disconnected: "移动数据未连接",
  no_sim: "无 SIM 卡",
  sim_wait: "SIM 卡正在初始化",
  locked: "SIM 卡已锁定",
  unavailable: "移动通信服务未就绪",
};

const networks = { wifi: "Wi‑Fi", mobile: "移动数据", other: "其他网络" };
const registration: Record<string, string> = {
  idle: "未注册", home: "已注册", searching: "正在搜索", denied: "注册被拒绝", roaming: "漫游",
};
const packetService: Record<string, string> = { detached: "未附着", attached: "已附着" };
type Priority = "wifi" | "mobile";
type Network = keyof typeof networks;

type Status = MobileDetails & {
  supported: boolean;
  state: keyof typeof labels;
  canDial?: boolean;
  canChoose?: boolean;
  simChoices?: number[];
  preferred?: Priority;
  ipv4?: Network | null;
  ipv6?: Network | null;
  apn?: string;
};

const choices = [
  { data: "wifi" as const, label: "Wi‑Fi 优先" },
  { data: "mobile" as const, label: "移动数据优先" },
];

function uplink(ipv4?: Network | null, ipv6?: Network | null) {
  if (ipv4 && ipv6 && ipv4 !== ipv6) return "IPv4 " + networks[ipv4] + " · IPv6 " + networks[ipv6];
  const network = ipv4 ?? ipv6;
  return network ? networks[network] : "暂无上网出口";
}

function MobilePanel() {
  const [status, setStatus] = useState<Status>();
  const [pending, setPending] = useState<"dial" | "priority">();
  const [error, setError] = useState<string>();
  const [draft, setDraft] = useState<string>();
  const [showDetails, setShowDetails] = useState(false);
  const [selectedSlot, setSelectedSlot] = useState<number>();
  const connected = status?.state === "connected";
  const simChoices = status?.simChoices ?? [];
  const simSlot = simChoices.length === 1 ? simChoices[0]
    : selectedSlot !== undefined && simChoices.includes(selectedSlot) ? selectedSlot : undefined;
  const needsSlot = !connected && simChoices.length > 1 && simSlot === undefined;
  const apn = draft ?? status?.apn ?? "";
  const measurements = Object.entries(status?.signal ?? {});
  const validApn = !apn || (apn.length <= 63 && /^[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*$/.test(apn));

  useEffect(() => {
    if (pending) return;
    let mounted = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const current = await call<[], Status>("get_mobile_status");
        if (mounted) setStatus(current);
      } catch {
        if (mounted) setStatus(undefined);
      } finally {
        if (mounted) timer = setTimeout(poll, 2500);
      }
    }
    void poll();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [pending]);

  async function changeDial() {
    if (!status?.canDial || pending || needsSlot || (!connected && !validApn)) return;
    setError(undefined);
    setPending("dial");
    try {
      setStatus(await call<[boolean, string, number | null], Status>("set_dial", !connected, apn, simSlot ?? null));
      setDraft(undefined);
    } catch {
      setError(connected ? "断开失败，请查看连接状态。" : "拨号失败，请检查 SIM 卡和 APN。");
    } finally {
      setPending(undefined);
    }
  }

  async function changePriority(priority: Priority) {
    if (pending || !status?.canChoose || status.preferred === priority) return;
    setError(undefined);
    setPending("priority");
    try {
      setStatus(await call<[Priority], Status>("set_network_priority", priority));
    } catch {
      setError("切换优先网络失败。");
    } finally {
      setPending(undefined);
    }
  }

  if (!status?.supported) {
    return (
      <PanelSection>
        <PanelSectionRow>
          <div role="status">{status ? "此设备未配置移动通信" : "正在读取移动通信状态…"}</div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const dialLabel = pending === "dial" ? (connected ? "正在断开…" : "正在拨号…") :
    connected ? "断开移动数据" : "连接移动数据";
  const DialButton = connected ? DialogButton : DialogButtonPrimary;

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <div data-armada-mobile-summary role="status" style={summaryStyle}>
            <div style={rowStyle}>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 19, lineHeight: 1.25, fontWeight: 600 }}>
                  {status.operator ? operatorName(status.operator) : "运营商待识别"}
                </div>
                {status.technology && (
                  <div style={secondaryStyle}>{[status.technology, status.bands?.join(" / ")].filter(Boolean).join(" · ")}</div>
                )}
              </div>
              {typeof status.signalPercent === "number" && (
                <div style={{ display: "flex", flexShrink: 0, alignItems: "center", gap: 6, ...secondaryStyle }}>
                  <SignalBars value={status.signalPercent} recent={status.signalRecent} />
                  <span>{status.signalRecent ? "" : "上次 "}{status.signalPercent}%</span>
                </div>
              )}
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 10 }}>
              {connected && <InternetIndicator status={status} size={16} />}
              <span>{connected ? internetLabel(status) : labels[status.state]}</span>
            </div>
          </div>
        </PanelSectionRow>
        {!connected && simChoices.length > 1 && (
          <PanelSectionRow>
            <Focusable flow-children="right" style={{ display: "flex", gap: 8 }}>
              {simChoices.map((number) => (
                <DialogButton key={number} style={{ flex: 1 }} disabled={!!pending}
                  aria-pressed={simSlot === number} onClick={() => setSelectedSlot(number)}>
                  {simSlot === number ? "✓ " : ""}卡槽 {number}
                </DialogButton>
              ))}
            </Focusable>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <DialButton style={fullButtonStyle}
            disabled={!status.canDial || !!pending || needsSlot || (!connected && !validApn)} onClick={changeDial}>
            {needsSlot ? "请选择 SIM 卡" : dialLabel}
          </DialButton>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="优先网络">
        <PanelSectionRow>
          <Focusable flow-children="right" style={{ display: "flex", gap: 8 }}>
            {choices.map((option) => {
              const selected = status.preferred === option.data;
              return (
                <DialogButton key={option.data}
                  style={{
                    flex: "1 1 0", minWidth: 0, minHeight: 42, paddingInline: 6,
                    background: selected ? "#2b4964" : undefined,
                    boxShadow: selected ? "inset 0 0 0 1px #7cb8ed" : undefined,
                  }}
                  disabled={!status.canChoose || !!pending}
                  onClick={() => void changePriority(option.data)}>
                  {selected && <span aria-label="当前优先">✓ </span>}{option.label}
                </DialogButton>
              );
            })}
          </Focusable>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ ...secondaryStyle, marginTop: 8 }} role="status">
            {pending === "priority" ? "正在切换优先网络…" : "当前出口 · " + uplink(status.ipv4, status.ipv6)}
          </div>
        </PanelSectionRow>
        {error && <PanelSectionRow><div role="alert" style={{ color: "#f4a0a2" }}>{error}</div></PanelSectionRow>}
      </PanelSection>

      <PanelSection>
        <PanelSectionRow>
          <DialogButton style={fullButtonStyle} onClick={() => setShowDetails((visible) => !visible)}>
            {showDetails ? "收起信号和 APN" : "信号和 APN 设置"} {showDetails ? "▴" : "▾"}
          </DialogButton>
        </PanelSectionRow>
        {showDetails && (
          <>
            <PanelSectionRow>
              <dl data-armada-mobile-details style={detailsStyle}>
                <Detail label="SIM 卡">{status.state === "no_sim" ? "无 SIM 卡" : Number(status.simSlot) > 0 ? "卡槽 " + status.simSlot : "等待识别"}</Detail>
                <Detail label="注册状态">{registration[status.registration ?? ""] ?? "未上报"}</Detail>
                <Detail label="数据服务">{packetService[status.packetService ?? ""] ?? "未上报"}</Detail>
                <Detail label="服务频段">{status.bands?.join(" / ") || "未上报"}</Detail>
                {measurements.map(([key, value]) => (
                  <Detail key={key} label={`${status.signalTechnology ?? ""} ${key.toUpperCase()}`.trim()}>
                    {value} {signalUnits[key as keyof typeof signalUnits]}
                  </Detail>
                ))}
                {connected && <Detail label="互联网状态">{connectionHealth(status)}</Detail>}
              </dl>
            </PanelSectionRow>
            <PanelSectionRow>
              <TextField label="APN"
                description={connected ? "断开移动数据后可编辑" : "留空使用运营商默认配置"} value={apn}
                disabled={!status.canDial || connected || !!pending}
                onChange={(event) => setDraft(event.currentTarget.value)} />
            </PanelSectionRow>
            {!validApn && <PanelSectionRow><div role="alert">APN 只使用字母、数字、点和连字符。</div></PanelSectionRow>}
          </>
        )}
      </PanelSection>
    </>
  );
}

const summaryStyle: CSSProperties = {
  background: "#23262e", borderRadius: 6, padding: 12, marginBottom: 8, color: "#f5f7fa",
};
const rowStyle: CSSProperties = {
  display: "flex", alignItems: "center", justifyContent: "space-between", columnGap: 12,
};
const fullButtonStyle: CSSProperties = { width: "100%", minHeight: 42 };
const secondaryStyle: CSSProperties = { color: "#bdc9d5", fontSize: 13, lineHeight: "1.45" };
const detailsStyle: CSSProperties = {
  display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px 16px", margin: 0, padding: 12,
  borderRadius: 6, background: "#23262e",
};

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt style={secondaryStyle}>{label}</dt>
      <dd style={{ margin: "2px 0 0", lineHeight: "1.35" }}>{children}</dd>
    </div>
  );
}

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
