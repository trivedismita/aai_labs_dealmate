import Link from 'next/link';

interface DealmateWordmarkProps {
  href?: string;
  className?: string;
}

export function DealmateWordmark({ href = '/feed', className = '' }: DealmateWordmarkProps) {
  return (
    <Link
      href={href}
      aria-label="Dealmate home"
      className={`font-display text-[22px] font-bold tracking-tight ${className}`}
    >
      <span className="text-fb">deal</span>
      <span className="text-ink">mate</span>
    </Link>
  );
}
