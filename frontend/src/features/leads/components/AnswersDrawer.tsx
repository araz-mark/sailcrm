import { Alert, Drawer, Flex, Skeleton, Typography } from 'antd'
import { useMemo } from 'react'
import { useBooking } from '@/features/bookings/hooks'
import type { BookingAnswer } from '@/features/bookings/types'

interface AnswersDrawerProps {
  /** Booking whose questionnaire is being read; null keeps the drawer shut. */
  bookingId: string | null
  onClose: () => void
}

interface AnswerGroup {
  section: string
  label: string
  items: { position: number; answer: BookingAnswer }[]
}

/**
 * The stored answers in one flat, numbered list.
 *
 * The general (universal) questions come first because every visitor is asked
 * them; the profession's own block keeps the order the API stored. Numbering
 * is assigned AFTER that ordering, so it always starts at 1 in the list as
 * read and carries on through the profession block — the API sorts by section
 * name, which would otherwise hand the general block numbers 5, 6, 7…
 */
function groupAnswers(answers: BookingAnswer[]): AnswerGroup[] {
  const bySection = new Map<string, { label: string; answers: BookingAnswer[] }>()

  for (const answer of answers) {
    const group = bySection.get(answer.section) ?? {
      label: answer.sectionLabel ?? answer.section,
      answers: [],
    }
    group.answers.push(answer)
    bySection.set(answer.section, group)
  }

  const ordered = [...bySection.entries()].sort(([left], [right]) => {
    if (left === right) {
      return 0
    }
    if (left === 'universal') {
      return -1
    }
    if (right === 'universal') {
      return 1
    }
    return 0
  })

  let position = 0
  return ordered.map(([section, group]) => ({
    section,
    label: group.label,
    items: group.answers.map((answer) => {
      position += 1
      return { position, answer }
    }),
  }))
}

/** The labels are what the visitor read; slugs only appear for options since removed. */
function answerValues(answer: BookingAnswer): string[] {
  return answer.answerLabels.length > 0 ? answer.answerLabels : answer.answerValues
}

/**
 * The questionnaire read in place, opened from the lead view.
 *
 * Staff no longer lose their place by jumping to the Bookings tab: the same
 * booking is fetched through the cached detail query the booking drawer uses,
 * so opening this after that costs no extra request.
 */
export function AnswersDrawer({ bookingId, onClose }: AnswersDrawerProps) {
  const detailQuery = useBooking(bookingId)
  const booking = detailQuery.data
  const groups = useMemo(() => groupAnswers(booking?.answers ?? []), [booking])

  return (
    <Drawer
      open={Boolean(bookingId)}
      onClose={onClose}
      width={560}
      destroyOnHidden
      styles={{ body: { padding: 0 } }}
      title="Answers"
    >
      {detailQuery.isLoading ? (
        <div style={{ padding: 24 }}>
          <Skeleton active paragraph={{ rows: 6 }} />
        </div>
      ) : null}

      {detailQuery.isError ? (
        <div style={{ padding: 24 }}>
          <Alert type="error" showIcon message="Could not load the answers for this booking." />
        </div>
      ) : null}

      {booking ? (
        <div style={{ padding: 24 }}>
          {booking.answers.length === 0 ? (
            <Typography.Text type="secondary">
              No answers were recorded for this booking.
            </Typography.Text>
          ) : (
            <Flex vertical gap={20}>
              {groups.map((group) => (
                <div key={group.section}>
                  {groups.length > 1 ? (
                    <Typography.Text
                      type="secondary"
                      style={{
                        display: 'block',
                        marginBottom: 10,
                        fontSize: 11,
                        textTransform: 'uppercase',
                        letterSpacing: 0.4,
                      }}
                    >
                      {group.label}
                    </Typography.Text>
                  ) : null}
                  <Flex vertical gap={16}>
                    {group.items.map((item) => (
                      <AnswerItem
                        key={`${group.section}-${item.answer.questionId}`}
                        position={item.position}
                        answer={item.answer}
                      />
                    ))}
                  </Flex>
                </div>
              ))}
            </Flex>
          )}
        </div>
      ) : null}
    </Drawer>
  )
}

function AnswerItem({ position, answer }: { position: number; answer: BookingAnswer }) {
  const values = answerValues(answer)

  return (
    <Flex gap={10} align="flex-start">
      <Typography.Text
        type="secondary"
        style={{ minWidth: 20, lineHeight: 1.6, fontVariantNumeric: 'tabular-nums' }}
      >
        {position}.
      </Typography.Text>
      <div style={{ flex: 1, minWidth: 0 }}>
        {/* Muted like disabled text: the question is the label, the reply is the value. */}
        <Typography.Text type="secondary" style={{ display: 'block', lineHeight: 1.6 }}>
          {answer.questionLabel}
        </Typography.Text>
        {values.length > 0 ? (
          <Flex vertical gap={2}>
            {values.map((value, index) => (
              // A multi-select answer reads as a list, one choice per line.
              <Typography.Text key={`${value}-${index}`}>{value}</Typography.Text>
            ))}
          </Flex>
        ) : null}
        {answer.answerText ? (
          <Typography.Text style={{ display: 'block', whiteSpace: 'pre-wrap' }}>
            {answer.answerText}
          </Typography.Text>
        ) : null}
        {values.length === 0 && !answer.answerText ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : null}
      </div>
    </Flex>
  )
}
