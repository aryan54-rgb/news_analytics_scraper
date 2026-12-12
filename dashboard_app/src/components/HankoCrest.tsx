import type { SVGProps } from 'react'

/** Bespoke Jade Dragon & Tea-House Hanko Crest — clean vector mark, no emoji. */
export function HankoCrest(props: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 40 40"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      {...props}
    >
      {/* Octagonal tea-house hanko frame */}
      <rect
        x="2"
        y="2"
        width="36"
        height="36"
        rx="9"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      {/* Sweeping Jade Dragon / River Godagawa wave */}
      <path
        d="M8 26.5C11.5 22 15.5 22 19 25.5C22.5 29 27 28.5 32 23.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
      {/* Curved tea-house roof eave */}
      <path
        d="M9.5 16.5C14 13.5 26 13.5 30.5 16.5"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        d="M14 15.5V21.5M26 15.5V21.5M12.5 21.5H27.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      {/* Peach blossom accent petal */}
      <circle cx="20" cy="10.2" r="2.1" fill="var(--secondary)" />
    </svg>
  )
}

/** Delicate 5-petal peach blossom seal used sparingly for editorial breaks. */
export function PeachBlossomMark(props: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      {...props}
    >
      <g fill="currentColor">
        <ellipse cx="12" cy="5.5" rx="2.3" ry="3.8" />
        <ellipse cx="18.2" cy="9.9" rx="2.3" ry="3.8" transform="rotate(72 18.2 9.9)" />
        <ellipse cx="15.8" cy="17.2" rx="2.3" ry="3.8" transform="rotate(144 15.8 17.2)" />
        <ellipse cx="8.2" cy="17.2" rx="2.3" ry="3.8" transform="rotate(216 8.2 17.2)" />
        <ellipse cx="5.8" cy="9.9" rx="2.3" ry="3.8" transform="rotate(288 5.8 9.9)" />
      </g>
      <circle cx="12" cy="12" r="2" fill="var(--accent)" />
    </svg>
  )
}
