import type { ReactNode } from "react";

export function ListRow({
  title,
  meta,
  trailing,
}: {
  title: ReactNode;
  meta?: ReactNode;
  trailing: ReactNode;
}) {
  return (
    <div className="ui-list-row">
      <div className="ui-list-leading">
        <div>{title}</div>
        {meta && <div className="field-help">{meta}</div>}
      </div>
      <div className="ui-list-trailing">{trailing}</div>
    </div>
  );
}
