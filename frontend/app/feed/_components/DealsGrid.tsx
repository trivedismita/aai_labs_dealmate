import type { DealUI, TaxonomyCategory } from "../_lib/types";
import { DealCard } from "./DealCard";

interface DealsGridProps {
  deals: DealUI[];
  loading?: boolean;
  onSave: (id: string) => void;
  onOpen: (id: string) => void;
  taxonomy?: TaxonomyCategory[];
}

export function DealsGrid({ deals, loading = false, onSave, onOpen, taxonomy }: DealsGridProps) {
  if (loading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {Array.from({ length: 8 }).map((_, i) => (
          <div
            key={i}
            className="glass overflow-hidden rounded-2xl"
            aria-hidden="true"
          >
            <div className="aspect-[4/3] animate-pulse bg-white/60" />
            <div className="space-y-2.5 p-3.5">
              <div className="h-3 w-1/3 animate-pulse rounded-full bg-white/70" />
              <div className="h-4 w-full animate-pulse rounded-full bg-white/70" />
              <div className="h-4 w-2/3 animate-pulse rounded-full bg-white/70" />
              <div className="h-6 w-1/4 animate-pulse rounded-full bg-white/70" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {deals.map((deal) => (
        <DealCard key={deal.id} deal={deal} onSave={onSave} onOpen={onOpen} taxonomy={taxonomy} />
      ))}
    </div>
  );
}
