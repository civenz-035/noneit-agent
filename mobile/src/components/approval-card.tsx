import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, View } from 'react-native';

import type { PendingApproval } from '../lib/api/types';
import { useAppTheme } from '../theme/theme-provider';
import { monoFont } from './markdown-view';
import { Button, tapFeedback } from './ui';

function pretty(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return '';
    try {
      return JSON.stringify(JSON.parse(trimmed), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function ApprovalCard({
  approvals,
  onDecide,
}: {
  approvals: PendingApproval[];
  onDecide: (approval: PendingApproval, approved: boolean) => void;
}) {
  const t = useAppTheme();
  if (approvals.length === 0) return null;

  return (
    <View style={{ gap: t.spacing.sm }}>
      {approvals.map((approval) => (
        <View
          key={approval.run_id}
          testID="approval-card"
          style={{
            borderRadius: t.radius.lg,
            borderWidth: 1,
            borderColor: t.colors.warnStrong,
            backgroundColor: t.colors.warnBg,
            padding: t.spacing.md,
            gap: t.spacing.sm,
          }}
        >
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm }}>
            <Ionicons name="shield-checkmark-outline" size={18} color={t.colors.warn} />
            <Text style={{ color: t.colors.textStrong, fontSize: t.fontSize.base, fontWeight: '700' }}>Approval needed</Text>
          </View>
          <Text style={{ color: t.colors.textSoft, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm }}>
            The agent wants to run {approval.pending_tool_calls.length === 1 ? 'this tool' : 'these tools'}. Nothing runs until you choose.
          </Text>
          {approval.pending_tool_calls.map((call, index) => {
            const args = pretty(call.arguments);
            return (
              <View
                key={call.id ?? `${call.name}:${index}`}
                style={{
                  borderRadius: t.radius.sm,
                  backgroundColor: t.colors.surface,
                  borderWidth: StyleSheet.hairlineWidth,
                  borderColor: t.colors.border,
                  padding: t.spacing.sm,
                  gap: t.spacing.xs,
                }}
              >
                <Text style={{ color: t.colors.textStrong, fontFamily: monoFont, fontSize: t.fontSize.sm, fontWeight: '700' }}>
                  {call.name}
                </Text>
                {args ? (
                  <Text selectable numberOfLines={8} style={{ color: t.colors.textSoft, fontFamily: monoFont, fontSize: t.fontSize.xs, lineHeight: 17 }}>
                    {args.length > 800 ? `${args.slice(0, 800)}\n…` : args}
                  </Text>
                ) : null}
              </View>
            );
          })}
          <View style={{ flexDirection: 'row', gap: t.spacing.sm }}>
            <Button
              label="Deny"
              variant="secondary"
              onPress={() => {
                tapFeedback('warning');
                onDecide(approval, false);
              }}
              style={{ flex: 1 }}
              testID="approval-deny"
            />
            <Button
              label="Approve"
              variant="primary"
              icon="checkmark"
              onPress={() => {
                tapFeedback('success');
                onDecide(approval, true);
              }}
              style={{ flex: 1 }}
              testID="approval-approve"
            />
          </View>
        </View>
      ))}
    </View>
  );
}
