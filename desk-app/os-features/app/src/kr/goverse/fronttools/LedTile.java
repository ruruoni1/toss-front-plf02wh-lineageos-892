package kr.goverse.fronttools;

import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

public final class LedTile extends TileService {
    @Override public void onStartListening() { show(); }
    @Override public void onClick() { Led led = new Led(this); led.set("on", !led.on()); show(); }
    private void show() {
        Tile tile = getQsTile();
        if (tile == null) return;
        Led led = new Led(this);
        tile.setState(led.on() ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.setSubtitle(led.on() ? Led.COLORS[led.color()] : "꺼짐");
        tile.updateTile();
    }
}
