import { HardDrive, Images, CircleDashed, Database, Info } from "lucide-react";
import { Button, Group, PageHeader, Row, Switch } from "../components/ui";
import { isTauri, pickFolder } from "../lib/engine";
import type { Settings as S } from "../lib/settings";

export default function Settings({ settings, update }: { settings: S; update: <K extends keyof S>(k: K, v: S[K]) => void }) {
  return (
    <div className="max-w-[680px]">
      <PageHeader title="Settings" subtitle="Defaults for new backups. You can still change them per backup." />
      <div className="space-y-7">
        <Group title="Storage" footer="Each backup gets its own dated folder with the archive, media and a manifest.json of SHA-256 hashes.">
          <Row icon={HardDrive} tint="linear-gradient(180deg,#5aa9f5,#2c78d6)" title="Save archives to"
            detail={<span className="selectable block truncate font-mono text-[11.5px]" title={settings.outDir}>{settings.outDir || "—"}</span>}>
            <Button size="sm" onClick={async () => { if (!isTauri) return; const p = await pickFolder("Where should WA-Vault save archives?"); if (p) update("outDir", p); }}>Change…</Button>
          </Row>
        </Group>

        <Group title="Defaults">
          <Row icon={Images} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Include media" detail="Photos, videos, voice notes and documents">
            <Switch checked={settings.includeMedia} onChange={(v) => update("includeMedia", v)} label="Include media" />
          </Row>
          <Row icon={CircleDashed} tint="linear-gradient(180deg,#5ec9d9,#2a95a8)" title="Include saved statuses" detail="Android only">
            <Switch checked={settings.includeStatuses} onChange={(v) => update("includeStatuses", v)} label="Include statuses" />
          </Row>
          <Row icon={Database} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="Keep decrypted database" detail="Useful for forensics; the archive does not need it">
            <Switch checked={settings.keepDb} onChange={(v) => update("keepDb", v)} label="Keep database" />
          </Row>
        </Group>

        <Group title="About">
          <Row icon={Info} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="WA-Vault 1.3.0" detail="Runs entirely on this PC. Goes online only if you ask it to install Apple's iPhone driver." />
        </Group>
      </div>
    </div>
  );
}
