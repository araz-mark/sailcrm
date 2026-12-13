import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Button, Flex, Input, Switch, Table, Typography } from 'antd'
import type { TableProps } from 'antd'
import type { BlogTableBlock } from '@/features/blogs/types'

interface TableRow {
  key: string
  cells: string[]
}

interface TableBlockEditorProps {
  block: BlogTableBlock
  onChange: (next: BlogTableBlock) => void
}

/**
 * Table block editor. Produces the `div.post-tablewrap > table.post-table`
 * markup the article stylesheet expects (see `serializeTable`).
 */
export function TableBlockEditor({ block, onChange }: TableBlockEditorProps) {
  const patch = (next: Partial<BlogTableBlock>) => onChange({ ...block, ...next })

  const updateColumn = (columnIndex: number, value: string) => {
    patch({
      columns: block.columns.map((column, index) => (index === columnIndex ? value : column)),
    })
  }

  const updateCell = (rowIndex: number, columnIndex: number, value: string) => {
    patch({
      rows: block.rows.map((row, index) =>
        index === rowIndex
          ? row.map((cell, cellIndex) => (cellIndex === columnIndex ? value : cell))
          : row,
      ),
    })
  }

  const addColumn = () => {
    patch({
      columns: [...block.columns, `Column ${block.columns.length + 1}`],
      rows: block.rows.map((row) => [...row, '']),
    })
  }

  const removeColumn = (columnIndex: number) => {
    if (block.columns.length <= 1) {
      return
    }
    patch({
      columns: block.columns.filter((_, index) => index !== columnIndex),
      rows: block.rows.map((row) => row.filter((_, index) => index !== columnIndex)),
    })
  }

  const addRow = () => {
    patch({ rows: [...block.rows, block.columns.map(() => '')] })
  }

  const removeRow = (rowIndex: number) => {
    if (block.rows.length <= 1) {
      return
    }
    patch({ rows: block.rows.filter((_, index) => index !== rowIndex) })
  }

  const data: TableRow[] = block.rows.map((cells, index) => ({
    key: String(index),
    cells,
  }))

  const columns: NonNullable<TableProps<TableRow>['columns']> = [
    ...block.columns.map((value, columnIndex) => ({
      title: (
        <Flex gap={4} align="center">
          <Input
            size="small"
            value={value}
            placeholder={`Column ${columnIndex + 1}`}
            onChange={(event) => updateColumn(columnIndex, event.target.value)}
            aria-label={`Header for column ${columnIndex + 1}`}
          />
          <Button
            size="small"
            type="text"
            danger
            icon={<DeleteOutlined />}
            disabled={block.columns.length <= 1}
            onClick={() => removeColumn(columnIndex)}
            aria-label={`Remove column ${columnIndex + 1}`}
          />
        </Flex>
      ),
      key: `column-${columnIndex}`,
      width: 180,
      render: (_value: unknown, record: TableRow) => (
        <Input
          size="small"
          value={record.cells[columnIndex] ?? ''}
          placeholder="Cell"
          onChange={(event) => updateCell(Number(record.key), columnIndex, event.target.value)}
          aria-label={`Row ${Number(record.key) + 1}, column ${columnIndex + 1}`}
        />
      ),
    })),
    {
      title: '',
      key: 'actions',
      width: 52,
      render: (_value: unknown, record: TableRow) => (
        <Button
          size="small"
          type="text"
          danger
          icon={<DeleteOutlined />}
          disabled={block.rows.length <= 1}
          onClick={() => removeRow(Number(record.key))}
          aria-label={`Remove row ${Number(record.key) + 1}`}
        />
      ),
    },
  ]

  return (
    <Flex vertical gap={10}>
      <Flex gap={12} wrap align="center">
        <Input
          value={block.caption}
          placeholder="Caption (screen readers only)"
          onChange={(event) => patch({ caption: event.target.value })}
          style={{ flex: 1, minWidth: 220 }}
          aria-label="Table caption"
        />
        <Flex align="center" gap={8}>
          <Switch
            size="small"
            checked={block.hasHeader}
            onChange={(checked) => patch({ hasHeader: checked })}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Header row
          </Typography.Text>
        </Flex>
      </Flex>

      <Table<TableRow>
        size="small"
        bordered
        pagination={false}
        columns={columns}
        dataSource={data}
        scroll={{ x: 'max-content' }}
      />

      <Flex gap={8} wrap>
        <Button size="small" icon={<PlusOutlined />} onClick={addRow}>
          Add row
        </Button>
        <Button size="small" icon={<PlusOutlined />} onClick={addColumn}>
          Add column
        </Button>
      </Flex>
    </Flex>
  )
}
