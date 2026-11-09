import type { IconProps } from ".";

/** 분석 과정: one input, a step, two outputs */
export function FlowIcon(props: IconProps) {
  return (
    <svg
      width={24}
      height={24}
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      {...props}
    >
      <circle cx="4.5" cy="12" r="2.5" stroke="currentColor" strokeWidth="1.5" />
      <rect x="10.75" y="5" width="2.5" height="14" rx="0.75" fill="currentColor" />
      <circle cx="19.5" cy="6.5" r="2.5" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="19.5" cy="17.5" r="2.5" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M7 12h3.75M13.25 9 17 7.2M13.25 15 17 16.8"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}
