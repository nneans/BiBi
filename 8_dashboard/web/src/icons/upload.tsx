import type { IconProps } from ".";

export function UploadIcon(props: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={20}
      height={20}
      viewBox="0 0 20 20"
      fill="none"
      {...props}
    >
      <path
        d="M10 12.917V3.333m0 0L6.25 7.083M10 3.333l3.75 3.75M3.333 12.5v1.667c0 1.38 1.12 2.5 2.5 2.5h8.334c1.38 0 2.5-1.12 2.5-2.5V12.5"
        stroke="currentColor"
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
