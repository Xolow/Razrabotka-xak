/** Streamline Flex Solid icons. */
import {
  ArrowRightIcon, CheckCircleIcon, ClockIcon, FolderInputIcon,
  HomeIcon, LayoutGridIcon, LogOutIcon, MoreHorizontalIcon, UsersIcon, XIcon,
  type StreamlinePath,
} from "@/lib/generated/solid-icons";
import { cn } from "@/lib/utils";

type IconProps = {
  size?: number;
  className?: string;
  strokeWidth?: number;
  color?: string;
  absoluteStrokeWidth?: boolean;
};

function makeIcon(paths: readonly StreamlinePath[]) {
  function Icon({
    size = 24,
    className,
    color = "currentColor",
  }: IconProps) {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width={size}
        height={size}
        viewBox="0 0 14 14"
        fill="none"
        className={cn("shrink-0", className)}
        aria-hidden
      >
        {paths.map((p, i) => (
          <path
            key={i}
            d={p.d}
            fill={color}
            fillRule={p.fillRule as "evenodd" | "nonzero" | undefined}
            clipRule={p.clipRule as "evenodd" | "nonzero" | undefined}
          />
        ))}
      </svg>
    );
  }
  Icon.displayName = "StreamlineSolidIcon";
  return Icon;
}

export const ArrowRight = makeIcon(ArrowRightIcon);
export const CheckCircle = makeIcon(CheckCircleIcon);
export const X = makeIcon(XIcon);
export const FolderInput = makeIcon(FolderInputIcon);
export const Clock = makeIcon(ClockIcon);
export const Users = makeIcon(UsersIcon);
export const LayoutGrid = makeIcon(LayoutGridIcon);
export const LogOut = makeIcon(LogOutIcon);
export const MoreHorizontal = makeIcon(MoreHorizontalIcon);
export const Home = makeIcon(HomeIcon);
