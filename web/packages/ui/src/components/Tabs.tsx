import type { ReactNode } from 'react';
import { Tab, TabList, TabPanel, Tabs } from 'react-aria-components';

export interface TabDef {
  id: string;
  label: string;
  content: ReactNode;
}

export function TabSet({
  tabs,
  selected,
  onSelect,
  label,
}: {
  tabs: TabDef[];
  selected: string;
  onSelect: (id: string) => void;
  label: string;
}) {
  return (
    <Tabs className="tabs" selectedKey={selected} onSelectionChange={(k) => onSelect(String(k))}>
      <TabList aria-label={label}>
        {tabs.map((t) => (
          <Tab key={t.id} id={t.id}>
            {t.label}
          </Tab>
        ))}
      </TabList>
      {tabs.map((t) => (
        <TabPanel key={t.id} id={t.id}>
          {t.content}
        </TabPanel>
      ))}
    </Tabs>
  );
}
