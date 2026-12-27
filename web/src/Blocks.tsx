import type { Block } from "./api";

export function Blocks({ blocks }: { blocks: Block[] }) {
  // Blocks have no identity of their own: a page returns the whole list anew.
  return blocks.map((block, index) => <OneBlock key={index} block={block} />);
}

function OneBlock({ block }: { block: Block }) {
  switch (block.kind) {
    case "text":
      return <p>{block.text}</p>;
    case "figures":
      return (
        <dl className="figures">
          {block.values.map(({ label, value }) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      );
    case "table":
      return (
        <section>
          <h2>{block.title}</h2>
          <div className="table-frame" tabIndex={0} role="region" aria-label={block.title}>
            <table>
              <thead>
                <tr>
                  {block.columns.map((column) => (
                    <th key={column} scope="col">
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, y) => (
                  <tr key={y}>
                    {row.map((cell, x) => (
                      <td key={x}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      );
  }
}
