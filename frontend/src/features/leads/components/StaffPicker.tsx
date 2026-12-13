import { DownOutlined, SearchOutlined } from '@ant-design/icons'
import {
  Avatar,
  Button,
  Checkbox,
  Flex,
  Input,
  Popover,
  Select,
  Tag,
  Typography,
  theme,
} from 'antd'
import { useMemo, useState } from 'react'
import type { User } from '@/features/users/types'

/**
 * Owner and follower pickers.
 *
 * The roster comes from `useActiveStaff`; an id that is no longer in it (a
 * deactivated account, or a roster that has not loaded) still renders, using
 * the short id so the tag can still be removed.
 */

const AVATAR_COLORS = ['#0B7A85', '#6941C6', '#0E7C66', '#B54708', '#1D4ED8', '#9E165F'] as const

function initials(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean)
  const first = parts[0]?.[0] ?? ''
  const last = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : ''
  return `${first}${last}`.toUpperCase() || '?'
}

function colorFor(seed: string): string {
  let hash = 0
  for (const char of seed) {
    hash = (hash * 31 + char.charCodeAt(0)) % AVATAR_COLORS.length
  }
  return AVATAR_COLORS[hash] ?? AVATAR_COLORS[0]
}

function staffName(user: User): string {
  return user.name?.trim() || user.email
}

function shortId(value: string): string {
  return value.slice(0, 8)
}

function StaffAvatar({ user, size }: { user: User; size: number }) {
  return (
    <Avatar
      size={size}
      style={{
        backgroundColor: colorFor(user.id),
        fontSize: size <= 20 ? 9 : 11,
        flexShrink: 0,
      }}
    >
      {initials(staffName(user))}
    </Avatar>
  )
}

interface StaffSelectProps {
  value: string | null
  users: User[]
  loading?: boolean
  disabled?: boolean
  onChange: (value: string | null) => void
}

/** Single owner, searchable, with the same avatar treatment as the roster. */
export function StaffSelect({ value, users, loading, disabled, onChange }: StaffSelectProps) {
  const byId = useMemo(() => new Map(users.map((user) => [user.id, user])), [users])
  const options = useMemo(() => {
    const roster: { value: string; label: string; disabled?: boolean }[] = users.map((user) => ({
      value: user.id,
      label: staffName(user),
    }))
    // An owner who has since been deactivated is not on the active roster; the
    // field still has to show something, and clearing it is still allowed.
    if (value && !loading && !users.some((user) => user.id === value)) {
      roster.push({ value, label: `Former staff (${shortId(value)})`, disabled: true })
    }
    return roster
  }, [users, value, loading])

  return (
    <Select<string>
      showSearch
      allowClear
      value={value ?? undefined}
      placeholder="Unassigned"
      loading={loading}
      disabled={disabled}
      options={options}
      filterOption={(input, option) =>
        String(option?.label ?? '')
          .toLowerCase()
          .includes(input.trim().toLowerCase())
      }
      optionRender={(option) => {
        const user = byId.get(String(option.value))
        return (
          <Flex align="center" gap={8}>
            {user ? <StaffAvatar user={user} size={20} /> : null}
            <span>{option.label}</span>
          </Flex>
        )
      }}
      onChange={(next) => onChange(next ?? null)}
      style={{ width: '100%' }}
      aria-label="Lead owner"
    />
  )
}

interface StaffMultiSelectProps {
  value: string[]
  users: User[]
  loading?: boolean
  disabled?: boolean
  placeholder?: string
  onChange: (value: string[]) => void
}

/**
 * Followers: selected people stay as removable chips, and the dropdown is a
 * searchable checklist, so a short roster still needs no scrolling.
 */
export function StaffMultiSelect({
  value,
  users,
  loading = false,
  disabled = false,
  placeholder = 'No followers',
  onChange,
}: StaffMultiSelectProps) {
  const { token } = theme.useToken()
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')

  const byId = useMemo(() => new Map(users.map((user) => [user.id, user])), [users])

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase()
    if (!term) {
      return users
    }
    return users.filter((user) => staffName(user).toLowerCase().includes(term))
  }, [users, search])

  const toggle = (id: string) => {
    onChange(value.includes(id) ? value.filter((item) => item !== id) : [...value, id])
  }

  const content = (
    <div style={{ width: 280 }}>
      <Input
        allowClear
        size="small"
        prefix={<SearchOutlined />}
        placeholder="Search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      <div style={{ maxHeight: 240, overflowY: 'auto', marginTop: 8 }}>
        {loading ? (
          <Typography.Text type="secondary">Loading staff…</Typography.Text>
        ) : filtered.length === 0 ? (
          <Typography.Text type="secondary">No staff match</Typography.Text>
        ) : (
          filtered.map((user) => {
            const checked = value.includes(user.id)
            return (
              <Flex
                key={user.id}
                align="center"
                gap={8}
                role="button"
                tabIndex={0}
                onClick={() => toggle(user.id)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    toggle(user.id)
                  }
                }}
                style={{
                  padding: '6px 4px',
                  borderRadius: token.borderRadiusSM,
                  cursor: 'pointer',
                  backgroundColor: checked ? token.colorFillQuaternary : undefined,
                }}
              >
                <Checkbox
                  checked={checked}
                  onChange={() => toggle(user.id)}
                  onClick={(event) => event.stopPropagation()}
                />
                <StaffAvatar user={user} size={22} />
                <Typography.Text ellipsis style={{ flex: 1 }}>
                  {staffName(user)}
                </Typography.Text>
              </Flex>
            )
          })
        )}
      </div>
    </div>
  )

  return (
    <Flex
      gap={4}
      wrap
      align="center"
      style={{
        minHeight: 34,
        padding: '4px 6px',
        border: `1px solid ${token.colorBorder}`,
        borderRadius: token.borderRadius,
        backgroundColor: disabled ? token.colorBgContainerDisabled : token.colorBgContainer,
      }}
    >
      {value.length === 0 ? (
        <Typography.Text
          type="secondary"
          style={{ fontSize: 12, paddingInline: 4, flex: 1, minWidth: 0 }}
        >
          {placeholder}
        </Typography.Text>
      ) : null}

      {value.map((id) => {
        const user = byId.get(id)
        return (
          <Tag
            key={id}
            closable={!disabled}
            onClose={(event) => {
              event.preventDefault()
              toggle(id)
            }}
            style={{ marginInlineEnd: 0, display: 'inline-flex', alignItems: 'center', gap: 4 }}
          >
            {user ? <StaffAvatar user={user} size={16} /> : null}
            {user ? staffName(user) : shortId(id)}
          </Tag>
        )
      })}

      <Popover
        content={content}
        trigger="click"
        open={disabled ? false : open}
        onOpenChange={setOpen}
        placement="bottomLeft"
      >
        <Button
          size="small"
          type="text"
          icon={<DownOutlined />}
          aria-label="Choose followers"
          disabled={disabled}
          style={{ marginInlineStart: 'auto', flexShrink: 0 }}
        />
      </Popover>
    </Flex>
  )
}
