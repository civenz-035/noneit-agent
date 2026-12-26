import { Ionicons } from '@expo/vector-icons';
import { Stack, useRouter } from 'expo-router';
import { useState } from 'react';
import { Platform, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Banner, Button, Field, IconButton, Screen, tapFeedback } from '../components/ui';
import { ApiError } from '../lib/api/client';
import { useConnection } from '../lib/connection';
import { normalizeBaseUrl } from '../lib/config';
import { useAppTheme } from '../theme/theme-provider';

const STEPS = [
  'Start the NoneIT agent on your computer or server.',
  'Make sure this phone can reach it — same Wi-Fi, or Tailscale on both devices.',
  'Paste the address, plus the token from PAR_API_TOKEN in your .env file.',
];

// On the web build served by the agent itself (/mobile), the page's own origin
// is the server — one tap fills it in and keeps API calls same-origin.
function detectServedOrigin(): string | null {
  if (Platform.OS !== 'web') return null;
  try {
    const loc = (globalThis as { location?: { origin?: string; pathname?: string } }).location;
    if (loc?.origin && loc.origin.startsWith('http') && loc.pathname?.startsWith('/mobile')) return loc.origin;
  } catch {
    // ignore
  }
  return null;
}

export default function ConnectScreen() {
  const t = useAppTheme();
  const router = useRouter();
  const { connection, connect, disconnect } = useConnection();
  const [servedOrigin] = useState<string | null>(detectServedOrigin);
  const [baseUrl, setBaseUrl] = useState(connection?.baseUrl ?? '');
  const [token, setToken] = useState(connection?.token ?? '');
  const [showToken, setShowToken] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const finish = () => {
    if (router.canGoBack()) router.back();
    else router.replace('/');
  };

  const submit = async () => {
    setError(null);
    let cleaned: string;
    try {
      cleaned = normalizeBaseUrl(baseUrl);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Check the server address.');
      return;
    }
    setBusy(true);
    try {
      const next = await connect(cleaned, token);
      setBaseUrl(next.baseUrl);
      tapFeedback('success');
      finish();
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not connect to that server.';
      const browserBlocked = Platform.OS === 'web' && err instanceof ApiError && err.status === 0;
      setError(
        browserBlocked
          ? `${message} A web page cannot call a different address directly: use "Use this server" above, or add this page's origin to CORS_ALLOW_ORIGINS on the server.`
          : message,
      );
    } finally {
      setBusy(false);
    }
  };

  const confirmDisconnect = async () => {
    await disconnect();
    setBaseUrl('');
    setToken('');
    setError(null);
  };

  return (
    <Screen edges={['left', 'right', 'bottom']}>
      <Stack.Screen options={{ title: connection ? 'Server' : 'Connect server' }} />
      <ScrollView
        contentContainerStyle={{ padding: t.spacing.lg, gap: t.spacing.lg, paddingBottom: t.spacing.xxl }}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        <View style={{ gap: t.spacing.sm }}>
          <Text style={{ color: t.colors.textStrong, fontSize: t.fontSize.xl, fontWeight: '700', letterSpacing: -0.4 }}>
            {connection ? 'Your server' : 'Connect to your agent'}
          </Text>
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.base, lineHeight: t.lineHeight.base }}>
            This app talks only to the noneIT agent server you run. Nothing is sent anywhere else.
          </Text>
        </View>

        {connection ? (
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
            <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontWeight: '600' }}>CONNECTED TO</Text>
            <Text selectable testID="connected-url" style={{ color: t.colors.textStrong, fontSize: t.fontSize.base, fontWeight: '600' }}>
              {connection.baseUrl}
            </Text>
            <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm }}>
              Token: {connection.token ? 'saved on this device' : 'not used'}
            </Text>
          </View>
        ) : null}

        <View style={{ gap: t.spacing.md }}>
          <Field
            label="Server address"
            testID="connect-url"
            value={baseUrl}
            onChangeText={setBaseUrl}
            placeholder="http://100.64.1.2:8000"
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="url"
            returnKeyType="next"
            helper="Same Wi-Fi: http://192.168.1.20:8000 · Tailscale: http://100.x.y.z:8000"
          />
          <View style={{ gap: t.spacing.xs }}>
            <Field
              label="Access token"
              testID="connect-token"
              value={token}
              onChangeText={setToken}
              placeholder="Paste PAR_API_TOKEN"
              autoCapitalize="none"
              autoCorrect={false}
              secureTextEntry={!showToken}
              returnKeyType="done"
              onSubmitEditing={() => void submit()}
              helper="Leave empty only if your server runs without a token."
              inputStyle={{ paddingRight: 48 }}
            />
            <View style={{ position: 'absolute', right: 2, top: 22 }}>
              <IconButton
                icon={showToken ? 'eye-off-outline' : 'eye-outline'}
                label={showToken ? 'Hide token' : 'Show token'}
                onPress={() => setShowToken((v) => !v)}
                size={20}
              />
            </View>
          </View>
        </View>

        {servedOrigin && baseUrl !== servedOrigin ? (
          <Button
            testID="connect-use-this-server"
            label="Use this server"
            variant="secondary"
            icon="server-outline"
            onPress={() => {
              setBaseUrl(servedOrigin);
              setError(null);
            }}
          />
        ) : null}
        {error ? <Banner testID="connect-error" kind="danger" text={error} /> : null}

        <Button
          testID="connect-submit"
          label={connection ? 'Save and test' : 'Test and connect'}
          icon="link-outline"
          onPress={() => void submit()}
          loading={busy}
          disabled={!baseUrl.trim()}
        />
        {connection ? (
          <Button testID="connect-disconnect" label="Disconnect this server" variant="danger" onPress={() => void confirmDisconnect()} />
        ) : null}

        <View style={{ padding: t.spacing.md, borderRadius: t.radius.lg, backgroundColor: t.colors.surface, gap: t.spacing.sm }}>
          <Text style={{ color: t.colors.textSoft, fontSize: t.fontSize.sm, fontWeight: '700' }}>Where do I find these?</Text>
          {STEPS.map((step, index) => (
            <View key={index} style={{ flexDirection: 'row', gap: t.spacing.sm }}>
              <View
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: 10,
                  alignItems: 'center',
                  justifyContent: 'center',
                  backgroundColor: t.colors.surface3,
                }}
              >
                <Text style={{ color: t.colors.textSoft, fontSize: 11, fontWeight: '700' }}>{index + 1}</Text>
              </View>
              <Text style={{ flex: 1, color: t.colors.muted, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm + 2 }}>{step}</Text>
            </View>
          ))}
          <View style={{ flexDirection: 'row', gap: t.spacing.xs, alignItems: 'center', marginTop: t.spacing.xs }}>
            <Ionicons name="lock-closed-outline" size={14} color={t.colors.muted} />
            <Text style={{ flex: 1, color: t.colors.muted, fontSize: t.fontSize.xs, lineHeight: t.lineHeight.xs }}>
              The token is stored in the phone keychain and never shown again on this screen.
            </Text>
          </View>
        </View>
      </ScrollView>
    </Screen>
  );
}
