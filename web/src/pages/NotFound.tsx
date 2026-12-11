import { SearchX } from "lucide-react";

import { Card, EmptyState, LinkButton, usePageTitle } from "../components/ui";

export function NotFound() {
  usePageTitle("Page not found");
  return (
    <Card>
      <EmptyState
        icon={<SearchX size={22} />}
        title="This page does not exist"
        action={
          <div className="flex flex-wrap justify-center gap-2">
            <LinkButton to="/">Home</LinkButton>
            <LinkButton to="/revenue" variant="secondary">Revenue reconciliations</LinkButton>
            <LinkButton to="/bank" variant="secondary">Bank reconciliations</LinkButton>
          </div>
        }
      >
        The link may be old, or the run may have been removed.
      </EmptyState>
    </Card>
  );
}
