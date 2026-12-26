package kr.goverse.fronttools;

import android.media.AudioManager;
import android.media.RingtoneManager;
import android.media.Ringtone;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class VolumeActivity extends Page {
    @Override void build() {
        LinearLayout g = group();
        add(g, "미디어", AudioManager.STREAM_MUSIC); add(g, "알림", AudioManager.STREAM_NOTIFICATION); add(g, "알람", AudioManager.STREAM_ALARM);
        tileButton(VolumeTile.class, getString(R.string.vol), R.drawable.ic_vol);
    }
    private void add(LinearLayout g, String title, int stream) {
        AudioManager am = getSystemService(AudioManager.class);
        int min = am.getStreamMinVolume(stream), max = am.getStreamMaxVolume(stream);
        TextView[] name = new TextView[1];
        name[0] = slider(item(g), title, percent(am.getStreamVolume(stream), max), min, max, am.getStreamVolume(stream), v -> {
            // 방해 금지 중에는 알림 소리를 바꾸지 못할 수 있다
            try { am.setStreamVolume(stream, v, 0); } catch (SecurityException ignored) { }
            name[0].setText(percent(am.getStreamVolume(stream), max));
        }, stream == AudioManager.STREAM_NOTIFICATION ? this::sample : null);
    }
    private void sample() {
        Ringtone r = RingtoneManager.getRingtone(this, RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION));
        if (r != null) r.play();
    }
    private static String percent(int v, int max) { return v == 0 ? "꺼짐" : Math.round(100f * v / max) + "%"; }
}
