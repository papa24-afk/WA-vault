/** Hand-drawn device renders (pure SVG, no assets). */

export function AndroidPhone({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 150 300" className={className} aria-hidden>
      <defs>
        <linearGradient id="a-body" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#3a3a40" /><stop offset=".5" stopColor="#1d1d21" /><stop offset="1" stopColor="#2b2b30" /></linearGradient>
        <linearGradient id="a-screen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#0d1712" /><stop offset="1" stopColor="#07090b" /></linearGradient>
        <linearGradient id="a-shine" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#fff" stopOpacity=".09" /><stop offset=".45" stopColor="#fff" stopOpacity="0" /></linearGradient>
      </defs>
      <rect x="2" y="2" width="146" height="296" rx="24" fill="url(#a-body)" />
      <rect x="2.5" y="2.5" width="145" height="295" rx="23.5" fill="none" stroke="#fff" strokeOpacity=".14" />
      <rect x="148" y="78" width="2.5" height="34" rx="1" fill="#2a2a2f" />
      <rect x="148" y="122" width="2.5" height="20" rx="1" fill="#2a2a2f" />
      <rect x="8" y="8" width="134" height="284" rx="19" fill="url(#a-screen)" />
      <circle cx="75" cy="22" r="4" fill="#000" stroke="#1f1f24" />
      {/* chat UI */}
      <rect x="18" y="40" width="20" height="20" rx="10" fill="#3ddc84" opacity=".85" />
      <rect x="44" y="44" width="52" height="5" rx="2.5" fill="#fff" opacity=".55" />
      <rect x="44" y="53" width="32" height="4" rx="2" fill="#fff" opacity=".22" />
      <rect x="18" y="76" width="74" height="22" rx="8" fill="#1b2027" />
      <rect x="58" y="104" width="74" height="22" rx="8" fill="#11402b" />
      <rect x="18" y="132" width="90" height="56" rx="8" fill="#1b2027" />
      <rect x="22" y="136" width="82" height="40" rx="5" fill="#2fd27a" opacity=".18" />
      <rect x="70" y="194" width="62" height="22" rx="8" fill="#11402b" />
      <rect x="18" y="222" width="56" height="22" rx="8" fill="#1b2027" />
      <rect x="18" y="262" width="96" height="18" rx="9" fill="#fff" opacity=".06" />
      <circle cx="124" cy="271" r="9" fill="#3ddc84" opacity=".85" />
      <rect x="8" y="8" width="134" height="284" rx="19" fill="url(#a-shine)" />
    </svg>
  );
}

export function IPhone({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 150 300" className={className} aria-hidden>
      <defs>
        <linearGradient id="i-body" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#d9d9de" /><stop offset=".35" stopColor="#8d8d94" /><stop offset=".7" stopColor="#c4c4ca" /><stop offset="1" stopColor="#6f6f76" /></linearGradient>
        <linearGradient id="i-screen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#0c0f14" /><stop offset="1" stopColor="#060708" /></linearGradient>
        <linearGradient id="i-shine" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#fff" stopOpacity=".1" /><stop offset=".45" stopColor="#fff" stopOpacity="0" /></linearGradient>
      </defs>
      <rect x="1" y="1" width="148" height="298" rx="30" fill="url(#i-body)" />
      <rect x="4" y="4" width="142" height="292" rx="27" fill="#0b0b0d" />
      <rect x="0" y="70" width="2" height="16" rx="1" fill="#9a9aa1" />
      <rect x="0" y="96" width="2" height="28" rx="1" fill="#9a9aa1" />
      <rect x="148" y="104" width="2" height="40" rx="1" fill="#9a9aa1" />
      <rect x="9" y="9" width="132" height="282" rx="23" fill="url(#i-screen)" />
      <rect x="54" y="16" width="42" height="12" rx="6" fill="#000" />
      {/* chat UI */}
      <rect x="17" y="40" width="20" height="20" rx="10" fill="#5aa9f5" opacity=".85" />
      <rect x="43" y="44" width="50" height="5" rx="2.5" fill="#fff" opacity=".55" />
      <rect x="43" y="53" width="30" height="4" rx="2" fill="#fff" opacity=".22" />
      <rect x="17" y="76" width="80" height="22" rx="11" fill="#1c1f25" />
      <rect x="55" y="104" width="78" height="22" rx="11" fill="#11402b" />
      <rect x="17" y="132" width="64" height="22" rx="11" fill="#1c1f25" />
      <rect x="45" y="160" width="88" height="56" rx="12" fill="#11402b" />
      <rect x="49" y="164" width="80" height="40" rx="9" fill="#5aa9f5" opacity=".16" />
      <rect x="17" y="222" width="70" height="22" rx="11" fill="#1c1f25" />
      <rect x="54" y="279" width="42" height="4" rx="2" fill="#fff" opacity=".35" />
      <rect x="9" y="9" width="132" height="282" rx="23" fill="url(#i-shine)" />
    </svg>
  );
}
