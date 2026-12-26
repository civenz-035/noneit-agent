import Constants from 'expo-constants';
import { Stack, useRouter } from 'expo-router';
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Banner, Button, Screen, tapFeedback } from '../components/ui';
import { maskToken } from '../lib/format';
import { probeServer, useConnection } from '../lib/connection';
import { useAppTheme, type ThemeMode } from '../theme/theme-provider';

const MODES: { value: ThemeMode; label: string; icon: 'phone-portrait-outline' | 'sunny-outline' | 'moon-outline' }[] = [
  { value: 'system', label: 'System', icon: 'phone-portrait-outline' },
  { value: 'light', label: 'Light', icon: 'sunny-outline' },
  { value: 'dark', label: 'Dark', icon: 'moon-outline' },
];

export default function SettingsScreen() {
  const t = useAppTheme();
  const router = useRouter();
  const { connection, disconnect } = useConnection();
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const testConnection = async () => {
    if (!connection) return;
    setTesting(true);
    setResult(null);
    try {
      const probe = await probeServer(connection.baseUrl, connection.token);
      setResult({
        ok: true,
        text: `Connected · ${probe.service} ${probe.version}${probe.model ? ` · model ${probe.model}` : ''}`,
      });
    } catch (err) {
      setResult({ ok: false, text: err instanceof Error ? err.message : 'Could not reach the server.' });
    } finally {
      setTesting(false);
    }
  };

  return (
    <Screen edges={['left', 'right', 'bottom']}>
      <Stack.Screen options={{ title: 'Settings' }} />
      <ScrollView contentContainerStyle={{ padding: t.spacing.lg, gap: t.spacing.xl, paddingBottom: t.spacing.xxl }}>
        <View style={{ gap: t.spacing.sm }}>
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontWeight: '700', letterSpacing: 0.6 }}>CONNECTION</Text>
          <View
            style={{
              padding: t.spacing.md,
              borderRadius: t.radius.lg,
              backgroundColor: t.colors.surface,
              borderWidth: StyleSheet.hairlineWidth,
              borderColor: t.colors.border,
              gap: t.spacing.xs,
            }}
          >
            <Text style={{ color: t.colors.textSoft, fontSize: t.fontSize.sm }}>Server</Text>
            <Text selectable testID="settings-server" style={{ color: t.colors.textStrong, fontSize: t.fontSize.base, fontWeight: '600' }}>
              {connection?.baseUrl ?? 'Not connected'}
            </Text>
            <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm }}>Token: {maskToken(connection?.token ?? '')}</Text>
          </View>
          {result ? (
            <Banner
              testID="settings-test-result"
              kind={result.ok ? 'live' : 'danger'}
              icon={result.ok ? 'checkmark-circle-outline' : 'warning-outline'}
              text={result.text}
            />
          ) : null}
          <View style={{ flexDirection: 'row', gap: t.spacing.sm }}>
            <Button testID="settings-test" label="Test connection" variant="secondary" onPress={() => void testConnection()} loading={testing} style={{ flex: 1 }} />
            <Button testID="settings-change-server" label="Change server" variant="secondary" icon="link-outline" onPress={() => router.push('/connect')} style={{ flex: 1 }} />
          </View>
          {connection ? (
            <Button
              label="Disconnect"
              variant="ghost"
              onPress={async () => {
                await disconnect();
                router.replace('/connect');
              }}
            />
          ) : null}
        </View>

        <View style={{ gap: t.spacing.sm }}>
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontWeight: '700', letterSpacing: 0.6 }}>APPEARANCE</Text>
          <View style={{ flexDirection: 'row', gap: t.spacing.sm }}>
            {MODES.map((mode) => {
              const selected = t.mode === mode.value;
              return (
                <Pressable
                  key={mode.value}
                  testID={`theme-${mode.value}`}
                  accessibilityRole="button"
                  accessibilityLabel={`${mode.label} appearance`}
                  accessibilityState={{ selected }}
                  onPress={() => {
                    tapFeedback('light');
                    t.setMode(mode.value);
                  }}
                  style={({ pressed }) => ({
                    flex: 1,
                    minHeight: 48,
                    borderRadius: t.radius.md,
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 2,
                    borderWidth: 1,
                    borderColor: selected ? t.colors.accent : t.colors.border,
                    backgroundColor: selected ? t.colors.surface3 : pressed ? t.colors.surface2 : 'transparent',
                  })}
                >
                  <Text style={{ color: selected ? t.colors.textStrong : t.colors.muted, fontSize: t.fontSize.sm, fontWeight: selected ? '700' : '500' }}>
                    {mode.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        <View style={{ gap: t.spacing.sm }}>
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontWeight: '700', letterSpacing: 0.6 }}>ABOUT</Text>
          <Text style={{ color: t.colors.textSoft, fontSize: t.fontSize.base, fontWeight: '600' }}>NoneIT Agent</Text>
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm + 2 }}>
            Version {Constants.expoConfig?.version ?? '1.0.0'}. Talks to your own NoneIT agent server; conversations, approvals and
            files stay there.
          </Text>
        </View>
      </ScrollView>
    </Screen>
  );
}
