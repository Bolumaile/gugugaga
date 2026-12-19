"""Logical-coordinate placement calculations; no Qt or screen-reading side effects."""
import math


def validate_area(area):
    x,y,w,h=map(float,area)
    if not all(math.isfinite(v) for v in (x,y,w,h)) or w<=0 or h<=0:
        raise ValueError('Invalid screen work area')
    return x,y,w,h


def clamp_position(area,size,position):
    x,y,w,h=validate_area(area)
    cw,ch=size
    px,py=position
    return (int(round(max(x,min(px,x+w-cw)))),int(round(max(y,min(py,y+h-ch)))))


def restore_placement(placement,screens,primary,size,anchor_offset,bottom_gap=8):
    """screens maps stable identifiers to (x,y,w,h); primary must identify one."""
    if not screens or primary not in screens:
        raise ValueError('No usable primary screen')
    chosen=placement.get('screen',primary) if placement else primary
    if chosen not in screens:
        chosen=primary
    area=screens[chosen]
    x,y,w,h=validate_area(area)
    cw,ch=size
    if placement:
        ax=x+max(0,min(1,placement['x']))*w
        ay=y+max(0,min(1,placement['y']))*h
        px,py=ax-anchor_offset[0],ay-anchor_offset[1]
        if placement.get('grounded'):
            py=y+h-ch-bottom_gap
    else:
        px,py=x+w-cw-140,y+h-ch-bottom_gap
    return chosen,clamp_position(area,size,(px,py))


def capture_placement(screen,area,size,position,anchor_offset,bottom_gap=8):
    x,y,w,h=validate_area(area)
    px,py=position
    ax,ay=px+anchor_offset[0],py+anchor_offset[1]
    return dict(screen=screen,x=max(0,min(1,(ax-x)/w)),y=max(0,min(1,(ay-y)/h)),
                grounded=abs(py-(y+h-size[1]-bottom_gap))<=2)


def fitted_height(requested,area,canvas_size,current_height,margin=8):
    _,_,w,h=validate_area(area)
    cw,ch=canvas_size
    fraction=min(1.,max(1.,w-2*margin)/cw,max(1.,h-2*margin)/ch)
    return max(1,min(int(requested),int(math.floor(current_height*fraction))))
