import React from 'react';

interface StatCardProps {
  label: string;
  value: string | number;
  subvalue?: string;
  badge?: string;
  badgeTone?: 'blue' | 'emerald' | 'amber' | 'rose' | 'slate';
  icon?: React.ReactNode;
}

const toneClasses: Record<NonNullable<StatCardProps['badgeTone']>, string> = {
  blue: 'bg-blue-50 text-blue-700 border-blue-200',
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  amber: 'bg-amber-50 text-amber-700 border-amber-200',
  rose: 'bg-rose-50 text-rose-700 border-rose-200',
  slate: 'bg-slate-100 text-slate-700 border-slate-200',
};

export const StatCard: React.FC<StatCardProps> = ({
  label,
  value,
  subvalue,
  badge,
  badgeTone = 'slate',
  icon,
}) => {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</span>
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <div className="mt-2 flex items-baseline justify-between gap-2">
        <div className="text-2xl font-semibold text-slate-900 tabular-nums">{value}</div>
        {badge && (
          <span
            className={`rounded border px-2 py-0.5 text-[11px] font-medium ${toneClasses[badgeTone]}`}
          >
            {badge}
          </span>
        )}
      </div>
      {subvalue && <div className="mt-1 text-xs text-slate-500">{subvalue}</div>}
    </div>
  );
};
