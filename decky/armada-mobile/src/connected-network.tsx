import { call } from "@decky/api";
import { Field, findSP } from "@decky/ui";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

const internet = {
  none: "无互联网", portal: "需要登录", limited: "联网受限", full: "互联网可用",
};

export const signalUnits = { rsrp: "dBm", rsrq: "dB", rssi: "dBm", snr: "dB" };

export type MobileDetails = {
  operator?: string;
  technology?: string;
  signalPercent?: number;
  signalRecent?: boolean;
  signal?: Partial<Record<keyof typeof signalUnits, number>>;
  signalTechnology?: string;
  bands?: string[];
  registration?: string;
  packetService?: string;
  simSlot?: string | number;
  mobileIpv4?: keyof typeof internet;
  mobileIpv6?: keyof typeof internet;
};

export function operatorName(operator?: string) {
  return operator === "CHN-UNICOM" ? "中国联通" : operator || "移动通信";
}

function internetStatus({ mobileIpv4, mobileIpv6 }: MobileDetails) {
  const families = [mobileIpv4, mobileIpv6];
  return (["full", "portal", "limited", "none"] as const).find((status) => families.includes(status));
}

export function InternetIndicator({ status, size = 20 }: { status: MobileDetails; size?: number }) {
  const health = internetStatus(status);
  const online = health === "full";
  const color = online ? "#59bf40" : health ? "#e56b6f" : "#a5aeb8";
  const stroke = online ? "M5.5 10l3 3 6-6" : health ? "M7 7l6 6m0-6l-6 6" : "M7 10h6";
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" aria-hidden="true"
      style={{ color, display: "block", flexShrink: 0 }}>
      <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" strokeWidth="1.8" />
      <path d={stroke} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function internetLabel(status: MobileDetails) {
  const health = internetStatus(status);
  return health ? internet[health] : "互联网状态待检测";
}

export function connectionHealth({ mobileIpv4, mobileIpv6 }: MobileDetails) {
  if (mobileIpv4 && mobileIpv6 && mobileIpv4 !== mobileIpv6) {
    return "IPv4 " + internet[mobileIpv4] + " · IPv6 " + internet[mobileIpv6];
  }
  const health = mobileIpv4 ?? mobileIpv6;
  return health ? internet[health] : "互联网状态待检测";
}

const connectedTitles = new Set(["已连接的网络", "已連線的網路", "Connected Networks"]);
const availableTitles = new Map([
  ["已找到网络", "已连接的网络"],
  ["已找到的網路", "已連線的網路"],
  ["Available Networks", "Connected Networks"],
  ["Found Networks", "Connected Networks"],
]);
type Connection = MobileDetails & { supported: boolean; state: string };

export function SignalBars({ value, recent }: { value?: number; recent?: boolean }) {
  const bars = typeof value === "number" && value > 0 ? Math.ceil(value / 25) : 0;
  const label = typeof value === "number"
    ? (recent ? "信号 " : "上次信号 ") + value + "%"
    : "信号未上报";
  return (
    <span role="img" aria-label={label} title={label}
      style={{ display: "inline-flex", alignItems: "end", gap: 2, width: 18, height: 18 }}>
      {[5, 8, 11, 15].map((height, index) => (
        <span key={height} aria-hidden="true"
          style={{ width: 3, height, background: "currentColor", opacity: index < bars ? 1 : 0.28 }} />
      ))}
    </span>
  );
}

export function ConnectedNetwork() {
  const [section, setSection] = useState<HTMLElement | null>(null);
  const [fallbackTitle, setFallbackTitle] = useState<string>();
  const [status, setStatus] = useState<Connection>();
  const [host, setHost] = useState<HTMLElement | null>(null);

  useEffect(() => {
    let frame = 0;
    let retry = 0;
    let popup: Window | undefined;
    let observer: MutationObserver | undefined;

    function findSection(doc: Document) {
      const headings = [...doc.querySelectorAll<HTMLElement>(
        ".DialogBody [role=region] > .SettingsDialogSubHeader[role=heading]",
      )].filter((heading) =>
        heading.getClientRects().length && !heading.closest("[data-armada-mobile-section]"));
      const connected = headings.find((heading) => connectedTitles.has(heading.textContent?.trim() ?? ""));
      const available = headings.find((heading) => availableTitles.has(heading.textContent?.trim() ?? ""));
      setFallbackTitle(connected ? undefined : availableTitles.get(available?.textContent?.trim() ?? ""));
      setSection((connected ?? available)?.parentElement ?? null);
    }
    function watch() {
      const current = findSP();
      if (current?.document.body && current !== popup) {
        observer?.disconnect();
        popup?.cancelAnimationFrame(frame);
        popup = current;
        const doc = current.document;
        observer = new MutationObserver(() => {
          current.cancelAnimationFrame(frame);
          frame = current.requestAnimationFrame(() => findSection(doc));
        });
        observer.observe(doc.body, {
          childList: true, subtree: true, attributes: true, attributeFilter: ["aria-hidden"],
        });
        findSection(doc);
      }
      retry = window.setTimeout(watch, 3000);
    }

    watch();
    return () => {
      observer?.disconnect();
      popup?.cancelAnimationFrame(frame);
      window.clearTimeout(retry);
    };
  }, []);

  useEffect(() => {
    if (!section) {
      setStatus(undefined);
      return;
    }
    let mounted = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await call<[], Connection>("get_mobile_status");
        if (mounted) setStatus(result);
      } catch {
        if (mounted) setStatus(undefined);
      } finally {
        if (mounted) timer = setTimeout(poll, 5000);
      }
    }
    void poll();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [section]);

  const connected = status?.supported && status.state === "connected";
  useEffect(() => {
    if (!connected || !section) {
      setHost(null);
      return;
    }
    const container = section.ownerDocument.createElement("div");
    if (fallbackTitle) {
      container.className = "DialogControlsSection DialogLabelledControlsSection DialogSettingsSection";
      container.setAttribute("data-armada-mobile-section", "");
      container.setAttribute("role", "region");
      container.setAttribute("aria-label", fallbackTitle);
      section.before(container);
    } else {
      section.append(container);
    }
    setHost(container);
    return () => container.remove();
  }, [connected, section, fallbackTitle]);

  if (!connected || !host) return null;
  return createPortal(
    <>
      {fallbackTitle && <div role="heading" className="SettingsDialogSubHeader">{fallbackTitle}</div>}
      <div data-armada-mobile-network role="status" style={{ marginBlockStart: fallbackTitle ? 0 : 6 }}>
        <Field icon={<InternetIndicator status={status} />}
          label={operatorName(status.operator) + " · " + (status.technology ?? "移动数据")}
          padding="standard" bottomSeparator="none" childrenLayout="inline"
          childrenContainerWidth="min" verticalAlignment="center" focusable={false}>
          <span style={{ display: "inline-flex", gap: 8, alignItems: "center", whiteSpace: "nowrap" }}>
            <span>{internetLabel(status)}</span>
            <SignalBars value={status.signalPercent} recent={status.signalRecent} />
          </span>
        </Field>
      </div>
    </>,
    host,
  );
}
