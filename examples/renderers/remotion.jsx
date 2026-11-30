import React from 'react';
import {AbsoluteFill, Composition, interpolate, registerRoot, useCurrentFrame} from 'remotion';

function Intro() {
  const frame = useCurrentFrame();
  const zoom = interpolate(frame, [0, 71], [1, 1.05]);
  return <AbsoluteFill style={{background:'#0d1930',color:'#fff',display:'flex',
    justifyContent:'center',alignItems:'center',fontFamily:'sans-serif'}}>
    <div style={{width:116,height:168,borderRadius:20,background:'#2579aa',
      border:'3px solid #68dcf3',transform:'scale('+zoom+')',display:'flex',
      justifyContent:'center',alignItems:'center',fontSize:21,fontWeight:700}}>
      STUDY
    </div>
    <div style={{position:'absolute',top:34,fontSize:24,fontWeight:700}}>Desk Lamp</div>
    <div style={{position:'absolute',bottom:28,borderRadius:9,background:'#12233a',
      color:'#fff',fontSize:13,padding:'7px 10px'}}>Meet the desk lamp.</div>
    <div style={{position:'absolute',height:3,width:2+frame*2,bottom:0,left:0,background:'#68dcf3'}}/>
  </AbsoluteFill>;
}

function Root() {
  return <Composition id="DeskLamp" component={Intro} width={192} height={320}
    fps={24} durationInFrames={72}/>;
}
registerRoot(Root);
